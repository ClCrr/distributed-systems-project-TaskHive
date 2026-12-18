import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

import redis
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

from src.tasks import TaskRequest

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
STREAM_NAME = os.getenv("STREAM_NAME", "taskhive:stream")
IDEMPOTENCY_TTL_SEC = int(os.getenv("IDEMPOTENCY_TTL_SEC", "86400"))

r = redis.Redis.from_url(REDIS_URL, decode_responses=True)
app = FastAPI(title="TaskHive API", version="1.0.0")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def payload_fingerprint(task_type: str, payload: dict) -> str:
    canonical = json.dumps({"type": task_type, "payload": payload}, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@app.get("/health")
def health():
    try:
        r.ping()
        return {"status": "ok", "redis": "connected"}
    except redis.RedisError as exc:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {exc}")


@app.post("/tasks", status_code=201)
def create_task(
    task: TaskRequest,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    payload_dict = task.payload.model_dump()
    fp = payload_fingerprint(task.type, payload_dict)
    task_id = str(uuid.uuid4())

    try:
        if idempotency_key:
            idemp_redis_key = f"idemp:{idempotency_key}"
            record = json.dumps({"task_id": task_id, "fingerprint": fp})
            created = r.set(idemp_redis_key, record, nx=True, ex=IDEMPOTENCY_TTL_SEC)

            if not created:
                existing = json.loads(r.get(idemp_redis_key))
                if existing["fingerprint"] != fp:
                    raise HTTPException(
                        status_code=409,
                        detail="Idempotency-Key ya utilizada con un payload distinto.",
                    )
                existing_task = json.loads(r.get(f"task:{existing['task_id']}"))
                return JSONResponse(
                    status_code=200,
                    content={
                        "task_id": existing_task["task_id"],
                        "status": existing_task["status"],
                        "deduplicated": True,
                    },
                )

        task_data = {
            "task_id": task_id,
            "idempotency_key": idempotency_key,
            "type": task.type,
            "payload": payload_dict,
            "status": "QUEUED",
            "final_worker_id": None,
            "result": None,
            "error": None,
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "attempts": [],
        }

        r.set(f"task:{task_id}", json.dumps(task_data))
        r.xadd(STREAM_NAME, {"task_id": task_id})

        return {
            "task_id": task_id,
            "status": "QUEUED",
            "deduplicated": False,
        }
    except HTTPException:
        raise
    except redis.RedisError as exc:
        raise HTTPException(status_code=503, detail=f"Broker unavailable: {exc}")


@app.get("/tasks/{task_id}")
def get_task(task_id: str):
    try:
        raw = r.get(f"task:{task_id}")
    except redis.RedisError as exc:
        raise HTTPException(status_code=503, detail=f"Store unavailable: {exc}")

    if raw is None:
        raise HTTPException(status_code=404, detail="Tarea no encontrada.")

    return json.loads(raw)
