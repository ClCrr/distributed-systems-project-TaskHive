# Arquitectura de TaskHive

TaskHive separa la recepción de peticiones, la cola/estado y la ejecución de cómputo en procesos independientes comunicados por la red interna de Docker.

## 1. Vista de componentes

```mermaid
flowchart LR
    C[Cliente<br/>curl / pytest / bench.py] -->|HTTP JSON| A[API Coordinador<br/>FastAPI :8000]
    A -->|SETNX / SET / XADD| R[(Redis 7<br/>Streams + Estado)]
    R -->|XREADGROUP / XAUTOCLAIM| W1[worker-1<br/>Python]
    R -->|XREADGROUP / XAUTOCLAIM| W2[worker-2<br/>perfil multi]
    W1 -->|SET resultado + XACK| R
    W2 -->|SET resultado + XACK| R
```

* **`api` (`src/api.py`):** valida contratos con Pydantic, aplica idempotencia, crea el registro inicial de la tarea y publica su `task_id` en el stream. Nunca ejecuta trabajo pesado.
* **`redis` (Redis 7):** actúa a la vez como broker de mensajes (`taskhive:stream` con grupo `taskhive:workers`) y almacén de estado (`task:{task_id}`, `idemp:{key}`).
* **`worker-1` y `worker-2` (`src/worker.py`):** consumen mensajes del grupo, ejecutan solo funciones del catálogo seguro (`src/tasks.py`), guardan el resultado y confirman el mensaje con `XACK`.

---

## 2. Contrato de la operación remota

| Operación | Endpoint | Entradas | Salida exitosa | Errores manejados |
| :--- | :--- | :--- | :--- | :--- |
| **Crear tarea** | `POST /tasks` | JSON `{type, payload}` y cabecera opcional `Idempotency-Key` | `201 Created` (`deduplicated: false`) o `200 OK` (`deduplicated: true`) con `{task_id, status, deduplicated}` | `422` tipo fuera del allowlist o payload inválido; `409` misma `Idempotency-Key` con payload distinto; `503` Redis no disponible |
| **Consultar tarea** | `GET /tasks/{task_id}` | `task_id` (UUID) en ruta | `200 OK` con estado, `final_worker_id`, `result` e historial `attempts[]` | `404` tarea no existe; `503` Redis no disponible |
| **Salud** | `GET /health` | Ninguna | `200 OK` `{status: "ok", redis: "connected"}` | `503` sin conexión a Redis |

---

## 3. Recorrido de una operación (con fallo controlado y recuperación)

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant A as API (FastAPI)
    participant R as Redis
    participant W1 as worker-1
    participant W2 as worker-2

    C->>A: POST /tasks (Idempotency-Key: k1, type: prime_count)
    A->>A: Valida allowlist y límites (Pydantic extra="forbid")
    A->>R: SET idemp:k1 NX + SET task:{id} (QUEUED) + XADD taskhive:stream
    A-->>C: 201 Created {task_id, status: QUEUED, deduplicated: false}

    W1->>R: XREADGROUP (recibe task_id)
    W1->>R: Actualiza task:{id} (status: RUNNING, attempt 1 = worker-1)
    Note over W1: Fallo controlado (docker compose kill worker-1)
    Note over R: El mensaje queda pendiente (PEL) sin XACK

    W2->>R: XAUTOCLAIM (tras VISIBILITY_TIMEOUT_MS = 10000 ms)
    W2->>R: Marca attempt 1 = INTERRUPTED_OR_TIMED_OUT y registra attempt 2 = worker-2
    W2->>W2: Ejecuta run_safe_task("prime_count", payload)
    W2->>R: Guarda result + status: COMPLETED + final_worker_id: worker-2 + XACK

    C->>A: GET /tasks/{task_id}
    A->>R: GET task:{id}
    A-->>C: 200 OK {status: COMPLETED, final_worker_id: worker-2, attempts: [w1, w2]}
```

### Escenarios clave del ciclo de vida
1. **Tarea nueva:** la API genera un `task_id`, guarda el estado `QUEUED` y publica en `taskhive:stream`. El primer worker libre la toma, la ejecuta y confirma con `XACK`.
2. **Reintento del cliente:** si el cliente reenvía `POST /tasks` con la misma `Idempotency-Key`, la API compara la huella SHA-256 del payload:
   * Mismo payload → devuelve `200 OK` con el `task_id` original sin encolar trabajo duplicado.
   * Distinto payload → devuelve `409 Conflict`.
3. **Reintento por fallo de worker:** si un worker muere antes de `XACK`, el mensaje permanece en la *Pending Entries List* (PEL). Al superar `VISIBILITY_TIMEOUT_MS` (10 s), otro worker lo reclama con `XAUTOCLAIM`, conserva el mismo `task_id` e incrementa `attempt`. Si se alcanza `MAX_ATTEMPTS` (3), la tarea pasa a `FAILED`.

---

## 4. Claves almacenadas en Redis

* `taskhive:stream`: stream de mensajes pendientes (solo transporta `task_id`).
* `task:{task_id}`: documento JSON con tipo, payload, estado (`QUEUED`, `RUNNING`, `COMPLETED`, `FAILED`), `final_worker_id`, `result` y arreglo `attempts`.
* `idemp:{Idempotency-Key}`: JSON con `task_id` y huella SHA-256 del payload (TTL de 24 h).
