import json
import logging
import os
import time
from datetime import datetime, timezone

import redis

from src.tasks import run_safe_task

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("taskhive.worker")

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
STREAM_NAME = os.getenv("STREAM_NAME", "taskhive:stream")
GROUP_NAME = os.getenv("GROUP_NAME", "taskhive:workers")
WORKER_ID = os.getenv("WORKER_ID", "worker-1")
VISIBILITY_TIMEOUT_MS = int(os.getenv("VISIBILITY_TIMEOUT_MS", "10000"))
MAX_ATTEMPTS = int(os.getenv("MAX_ATTEMPTS", "3"))

r = redis.Redis.from_url(REDIS_URL, decode_responses=True)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_group() -> None:
    while True:
        try:
            r.xgroup_create(STREAM_NAME, GROUP_NAME, id="0", mkstream=True)
            log.info("[%s] Grupo '%s' creado sobre '%s'", WORKER_ID, GROUP_NAME, STREAM_NAME)
            return
        except redis.ResponseError as exc:
            if "BUSYGROUP" in str(exc):
                log.info("[%s] Conectado al grupo existente '%s'", WORKER_ID, GROUP_NAME)
                return
            raise
        except redis.RedisError as exc:
            log.warning("[%s] Esperando a Redis (%s)...", WORKER_ID, exc)
            time.sleep(1)


def process_message(msg_id: str, fields: dict, reclaimed: bool = False) -> None:
    task_id = fields.get("task_id")
    if not task_id:
        r.xack(STREAM_NAME, GROUP_NAME, msg_id)
        return

    task_key = f"task:{task_id}"
    raw = r.get(task_key)
    if raw is None:
        r.xack(STREAM_NAME, GROUP_NAME, msg_id)
        return

    task = json.loads(raw)

    # Protección ante entrega duplicada si el worker anterior murió justo antes del XACK
    if task["status"] in ("COMPLETED", "FAILED"):
        r.xack(STREAM_NAME, GROUP_NAME, msg_id)
        return

    # Marcar intentos previos inconclusos como interrumpidos
    for prev in task["attempts"]:
        if prev["status"] == "RUNNING":
            prev["status"] = "INTERRUPTED_OR_TIMED_OUT"

    if len(task["attempts"]) >= MAX_ATTEMPTS:
        task["status"] = "FAILED"
        task["error"] = f"Se superó el máximo de intentos ({MAX_ATTEMPTS})"
        task["updated_at"] = now_iso()
        r.set(task_key, json.dumps(task))
        r.xack(STREAM_NAME, GROUP_NAME, msg_id)
        log.error("[%s] task=%s marcada como FAILED (max attempts)", WORKER_ID, task_id)
        return

    attempt_num = len(task["attempts"]) + 1
    attempt_record = {
        "attempt": attempt_num,
        "worker_id": WORKER_ID,
        "status": "RUNNING",
        "reclaimed": reclaimed,
        "started_at": now_iso(),
    }
    task["attempts"].append(attempt_record)
    task["status"] = "RUNNING"
    task["updated_at"] = now_iso()
    r.set(task_key, json.dumps(task))

    log.info(
        "[%s] Iniciando task=%s type=%s attempt=%d reclaimed=%s",
        WORKER_ID, task_id, task["type"], attempt_num, reclaimed,
    )

    t0 = time.perf_counter()
    try:
        result = run_safe_task(task["type"], task["payload"])
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)

        attempt_record["status"] = "COMPLETED"
        attempt_record["finished_at"] = now_iso()
        attempt_record["duration_ms"] = duration_ms

        task["status"] = "COMPLETED"
        task["final_worker_id"] = WORKER_ID
        task["result"] = result
        task["updated_at"] = now_iso()

        r.set(task_key, json.dumps(task))
        r.xack(STREAM_NAME, GROUP_NAME, msg_id)

        log.info(
            "[%s] Completada task=%s attempt=%d duration_ms=%.2f",
            WORKER_ID, task_id, attempt_num, duration_ms,
        )
    except Exception as exc:
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        attempt_record["status"] = "ERROR"
        attempt_record["error"] = str(exc)
        attempt_record["finished_at"] = now_iso()
        attempt_record["duration_ms"] = duration_ms
        task["updated_at"] = now_iso()
        r.set(task_key, json.dumps(task))
        log.exception("[%s] Error en task=%s: %s", WORKER_ID, task_id, exc)


def main() -> None:
    init_group()
    log.info("[%s] Listo (visibility_timeout=%dms)", WORKER_ID, VISIBILITY_TIMEOUT_MS)

    while True:
        try:
            # 1. Revisar si hay tareas huérfanas de un worker caído
            _, claimed, _ = r.xautoclaim(
                STREAM_NAME,
                GROUP_NAME,
                WORKER_ID,
                min_idle_time=VISIBILITY_TIMEOUT_MS,
                start_id="0-0",
                count=1,
            )
            if claimed:
                for msg_id, fields in claimed:
                    process_message(msg_id, fields, reclaimed=True)
                continue

            # 2. Leer nuevas tareas del stream
            response = r.xreadgroup(
                GROUP_NAME,
                WORKER_ID,
                {STREAM_NAME: ">"},
                count=1,
                block=2000,
            )
            if response:
                for _, messages in response:
                    for msg_id, fields in messages:
                        process_message(msg_id, fields, reclaimed=False)
        except redis.RedisError as exc:
            log.warning("[%s] Error de conexión con Redis: %s", WORKER_ID, exc)
            time.sleep(1)


if __name__ == "__main__":
    main()
