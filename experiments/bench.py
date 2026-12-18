import argparse
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import httpx


def percentile(sorted_values: list[float], p: float) -> float:
    if not sorted_values:
        return 0.0
    idx = min(int(len(sorted_values) * p), len(sorted_values) - 1)
    return sorted_values[idx]


def run_one_task(client: httpx.Client, body: dict) -> tuple[float, str]:
    t0 = time.perf_counter()
    resp = client.post("/tasks", json=body)
    resp.raise_for_status()
    task_id = resp.json()["task_id"]

    while True:
        poll = client.get(f"/tasks/{task_id}")
        poll.raise_for_status()
        data = poll.json()
        if data["status"] == "COMPLETED":
            elapsed_ms = (time.perf_counter() - t0) * 1000
            return elapsed_ms, data["final_worker_id"]
        if data["status"] == "FAILED":
            raise RuntimeError(f"Tarea {task_id} falló: {data.get('error')}")
        time.sleep(0.05)


def run_workload(
    api_url: str,
    name: str,
    count: int,
    body: dict,
    concurrency: int = 20,
) -> dict:
    limits = httpx.Limits(max_connections=concurrency + 10)
    with httpx.Client(base_url=api_url, timeout=30.0, limits=limits) as client:
        t_start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = [pool.submit(run_one_task, client, body) for _ in range(count)]
            results = [f.result() for f in futures]
        total_s = time.perf_counter() - t_start

    latencies = sorted(r[0] for r in results)
    workers = Counter(r[1] for r in results)

    return {
        "name": name,
        "count": count,
        "total_s": round(total_s, 2),
        "throughput": round(count / total_s, 2),
        "p50_ms": round(percentile(latencies, 0.50), 1),
        "p95_ms": round(percentile(latencies, 0.95), 1),
        "w1": workers.get("worker-1", 0),
        "w2": workers.get("worker-2", 0),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark reproducible de TaskHive")
    parser.add_argument("--label", required=True, help="Etiqueta del escenario (single | multi)")
    parser.add_argument("--api-url", default="http://localhost:8000")
    args = parser.parse_args()

    sample_text = (
        "TaskHive distribuye tareas seguras entre workers independientes "
        "para medir paralelismo real y costo de coordinacion en red. "
    ) * 2

    workloads = [
        ("20 x prime_count (limit=250000)", 20, {"type": "prime_count", "payload": {"limit": 250_000}}),
        ("100 x text_stats (texto corto)", 100, {"type": "text_stats", "payload": {"text": sample_text}}),
    ]

    print(f"\n=== Benchmark TaskHive [{args.label}] ===")
    print("| Carga | Escenario | Tiempo total (s) | Throughput (tareas/s) | p50 (ms) | p95 (ms) | Distribución (w1 / w2) |")
    print("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")

    for name, count, body in workloads:
        m = run_workload(args.api_url, name, count, body)
        print(
            f"| {m['name']} | {args.label} | {m['total_s']} | {m['throughput']} | "
            f"{m['p50_ms']} | {m['p95_ms']} | {m['w1']} / {m['w2']} |"
        )


if __name__ == "__main__":
    main()
