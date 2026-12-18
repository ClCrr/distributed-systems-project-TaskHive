import hashlib
import math
from typing import Annotated, Literal, Union
from pydantic import BaseModel, ConfigDict, Field


class PrimeCountPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(..., ge=1, le=1_000_000)


class TextStatsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(..., min_length=1, max_length=10_000)


class PrimeCountTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["prime_count"]
    payload: PrimeCountPayload


class TextStatsTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["text_stats"]
    payload: TextStatsPayload


TaskRequest = Annotated[
    Union[PrimeCountTask, TextStatsTask],
    Field(discriminator="type"),
]


def _count_primes(limit: int) -> dict:
    """Cuenta primos hasta `limit` usando división por prueba (CPU-bound)."""
    count = 0
    for n in range(2, limit + 1):
        is_prime = True
        root = int(math.isqrt(n))
        for d in range(2, root + 1):
            if n % d == 0:
                is_prime = False
                break
        if is_prime:
            count += 1
    return {"limit": limit, "count": count}


def _text_stats(text: str) -> dict:
    """Calcula métricas básicas y hash SHA-256 de un texto acotado."""
    words = text.split()
    return {
        "characters": len(text),
        "words": len(words),
        "unique_words": len({w.lower() for w in words}),
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


# Despacho seguro por allowlist (sin eval, exec ni pickle)
SAFE_HANDLERS = {
    "prime_count": lambda p: _count_primes(p["limit"]),
    "text_stats": lambda p: _text_stats(p["text"]),
}


def run_safe_task(task_type: str, payload: dict) -> dict:
    handler = SAFE_HANDLERS.get(task_type)
    if handler is None:
        raise ValueError(f"Tipo de tarea no permitido: {task_type}")
    return handler(payload)
