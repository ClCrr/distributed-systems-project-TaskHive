import os
import subprocess
import time
import uuid

import httpx
import pytest

BASE_URL = os.getenv("TASKHIVE_URL", "http://localhost:8000")


def wait_for_completion(client: httpx.Client, task_id: str, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = client.get(f"/tasks/{task_id}")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in ("COMPLETED", "FAILED"):
            return data
        time.sleep(0.1)
    pytest.fail(f"La tarea {task_id} no terminó en {timeout}s")


@pytest.fixture(scope="module")
def client():
    with httpx.Client(base_url=BASE_URL, timeout=10.0) as c:
        yield c


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_prime_count_task_and_worker_traceability(client):
    resp = client.post("/tasks", json={"type": "prime_count", "payload": {"limit": 100}})
    assert resp.status_code == 201
    body = resp.json()
    assert body["deduplicated"] is False

    result = wait_for_completion(client, body["task_id"])
    assert result["status"] == "COMPLETED"
    assert result["result"] == {"limit": 100, "count": 25}
    assert result["final_worker_id"] in ("worker-1", "worker-2")
    assert len(result["attempts"]) == 1
    assert result["attempts"][0]["worker_id"] == result["final_worker_id"]


def test_text_stats_task(client):
    resp = client.post(
        "/tasks",
        json={"type": "text_stats", "payload": {"text": "Hola mundo hola TaskHive"}},
    )
    assert resp.status_code == 201
    task_id = resp.json()["task_id"]

    result = wait_for_completion(client, task_id)
    assert result["status"] == "COMPLETED"
    assert result["result"]["words"] == 4
    assert result["result"]["unique_words"] == 3
    assert len(result["result"]["sha256"]) == 64


@pytest.mark.parametrize(
    "bad_body",
    [
        {"type": "eval", "payload": {"code": "__import__('os').system('id')"}},
        {"type": "shell", "payload": {"cmd": "ls"}},
        {"type": "prime_count", "payload": {"limit": 100, "extra_field": "nope"}},
        {"type": "prime_count", "payload": {"limit": 0}},
        {"type": "prime_count", "payload": {"limit": 2_000_000}},
        {"type": "text_stats", "payload": {"text": ""}},
    ],
)
def test_rejects_arbitrary_code_and_invalid_payloads(client, bad_body):
    resp = client.post("/tasks", json=bad_body)
    assert resp.status_code == 422


def test_idempotency_distinguishes_retry_from_new_task(client):
    key = f"test-idemp-{uuid.uuid4()}"
    payload = {"type": "text_stats", "payload": {"text": "peticion idempotente"}}

    r1 = client.post("/tasks", json=payload, headers={"Idempotency-Key": key})
    assert r1.status_code == 201
    t1 = r1.json()
    assert t1["deduplicated"] is False

    # Reintento con la misma clave y mismo payload -> devuelve la tarea original
    r2 = client.post("/tasks", json=payload, headers={"Idempotency-Key": key})
    assert r2.status_code == 200
    t2 = r2.json()
    assert t2["deduplicated"] is True
    assert t2["task_id"] == t1["task_id"]

    # Misma clave con distinto payload -> 409 Conflict
    other_payload = {"type": "text_stats", "payload": {"text": "otro contenido"}}
    r3 = client.post("/tasks", json=other_payload, headers={"Idempotency-Key": key})
    assert r3.status_code == 409


def test_nonexistent_task_returns_404(client):
    resp = client.get(f"/tasks/{uuid.uuid4()}")
    assert resp.status_code == 404


@pytest.mark.skipif(
    os.getenv("RUN_FAILOVER") != "1",
    reason="Ejecutar en modo multi con: RUN_FAILOVER=1 pytest -v tests/ -k failover",
)
def test_controlled_failover_recovers_task_on_other_worker(client):
    # Tarea suficientemente pesada para matarla en plena ejecución
    resp = client.post("/tasks", json={"type": "prime_count", "payload": {"limit": 800_000}})
    assert resp.status_code == 201
    task_id = resp.json()["task_id"]

    # Esperar a que algún worker tome el intento 1
    first_worker = None
    deadline = time.time() + 10
    while time.time() < deadline:
        data = client.get(f"/tasks/{task_id}").json()
        if data["attempts"]:
            first_worker = data["attempts"][0]["worker_id"]
            break
        time.sleep(0.05)

    assert first_worker is not None, "Ningún worker tomó la tarea a tiempo"

    try:
        # Matar abruptamente al worker que tomó el intento 1
        subprocess.run(["docker", "compose", "kill", first_worker], check=True)

        # Esperar recuperación vía XAUTOCLAIM (> VISIBILITY_TIMEOUT_MS = 10s)
        final = wait_for_completion(client, task_id, timeout=35.0)
        assert final["status"] == "COMPLETED"
        assert final["final_worker_id"] != first_worker
        assert len(final["attempts"]) >= 2
        assert final["attempts"][0]["status"] == "INTERRUPTED_OR_TIMED_OUT"
        assert final["attempts"][1]["reclaimed"] is True
    finally:
        # Levantar de nuevo el worker caído para dejar el entorno limpio
        subprocess.run(["docker", "compose", "--profile", "multi", "up", "-d"], check=False)
