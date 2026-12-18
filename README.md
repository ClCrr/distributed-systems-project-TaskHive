# TaskHive

Prototipo minimalista de ejecución distribuida de tareas seguras en Python. Recibe trabajos de un catálogo cerrado de operaciones, los reparte entre trabajadores independientes y permite rastrear qué trabajador atendió cada tarea y cómo se recupera ante fallos o reintentos.

## 1. El problema y quién lo experimenta

**Quién lo experimenta:** Un equipo de desarrollo o un servicio backend que recibe peticiones de clientes con cargas mixtas (algunas rápidas y otras intensivas en CPU) y necesita ejecutarlas de forma asíncrona, segura y trazable.

**El problema central:**
1. **Trazabilidad:** Saber exactamente qué trabajador procesó cada tarea y en qué intento se completó.
2. **Fallos y reintentos:** Garantizar que una tarea no se pierda si un trabajador muere a mitad de ejecución, y distinguir un **reintento del cliente** (no duplicar trabajo) de una **tarea nueva**.
3. **Seguridad:** Evitar la ejecución de código arbitrario enviado por clientes (`eval`, `exec`, scripts o deserialización insegura).

---

## 2. Por qué distribuir (y comparación con una alternativa centralizada)

### Alternativa centralizada razonable
Un único servicio FastAPI en un solo contenedor que procesa las tareas en segundo plano (`BackgroundTasks` o hilos en memoria) y guarda el estado en un diccionario o archivo SQLite local.

* **Dónde funciona bien:** Cargas bajas, tareas muy cortas y escenarios donde perder tareas en curso tras un reinicio es aceptable.
* **Dónde falla:**
  * El GIL de Python limita el paralelismo real en tareas intensivas de CPU.
  * Si el proceso se cae o se reinicia, las tareas en curso se pierden sin recuperación automática.
  * No es posible agregar capacidad de cómputo sin escalar verticalmente el único nodo.

### Qué necesidad resuelve la distribución en TaskHive
TaskHive separa el sistema en tres piezas simples comunicadas por red interna de Docker: **API coordinadora** (FastAPI), **cola/estado** (Redis Streams) y **trabajadores independientes** (`worker-1`, `worker-2`).

| Aspecto | Alternativa centralizada (1 proceso) | TaskHive distribuido (API + Redis + Workers) |
| :--- | :--- | :--- |
| **Paralelismo CPU en Python** | Limitado por el GIL en un solo proceso | Real: cada worker es un proceso/contenedor independiente |
| **Caída de un trabajador** | Se pierden las tareas en ejecución | Otro worker reclama la tarea pendiente (`XAUTOCLAIM`) |
| **Trazabilidad** | Todo ocurre en el mismo proceso | Cada intento registra `worker_id`, estado y tiempos |
| **Costo operativo** | Mínimo (1 contenedor, sin red interna) | Mayor: latencia de red, serialización y gestión de timeouts |

**Tipos de tareas seguras (catálogo cerrado / allowlist):**
* `prime_count`: cuenta números primos hasta un límite acotado (carga intensiva en CPU para evidenciar paralelismo).
* `text_stats`: calcula conteo de palabras y hash SHA-256 de un texto acotado (carga ligera para evidenciar el costo fijo de distribución).

**Distinción entre tarea nueva y reintento:**
* **Reintento del cliente:** se controla con la cabecera `Idempotency-Key`. Si se repite con el mismo payload, la API devuelve el `task_id` original sin encolar trabajo nuevo.
* **Reintento por fallo interno:** si un worker cae antes de confirmar (`XACK`), otro worker reclama el mismo mensaje tras el *visibility timeout*, conserva el mismo `task_id` e incrementa el contador de intentos (`attempt`).

---

## 3. Cómo ejecutarlo (comandos reproducibles)

### Prerrequisitos
* Docker Engine / Docker Desktop con Compose v2 (o entorno Dev Container del curso).
* `make`, `curl` y `jq` (incluidos en el contenedor de desarrollo).

### Iniciar la solución
```bash
# Modo 1 trabajador (línea base centralizada/única)
make up-single

# Modo distribuido (2 trabajadores: worker-1 y worker-2)
make up-multi
```

### Probar la operación básica manualmente
```bash
# 1. Enviar una tarea segura con clave de idempotencia
curl -s -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: demo-001" \
  -d '{"type": "prime_count", "payload": {"limit": 200000}}' | jq

# 2. Consultar estado, worker asignado e historial de intentos
curl -s http://localhost:8000/tasks/<TASK_ID> | jq
```

### Ejecutar pruebas y experimentos reproducibles
```bash
# Pruebas automatizadas (contratos, rechazo de código/tipos inválidos e idempotencia)
make test

# Comparativa de rendimiento: 1 worker vs 2 workers
make bench-single
make bench-multi

# Simular fallo controlado matando worker-1 en ejecución
make kill-worker1
```

### Limpiar el entorno
```bash
# Detiene contenedores y borra volúmenes/estado de Redis para reiniciar limpio
make down
```

---

## 4. Evidencia y conclusiones

> Completar con los datos obtenidos en tu máquina al ejecutar `experiments/`.

### Experimento 1: 1 worker vs. 2 workers
| Carga | Workers | Tiempo total (s) | Throughput (tareas/s) | Distribución (w1 / w2) |
| :--- | :---: | :---: | :---: | :---: |
| 20 × `prime_count` (`limit=250000`) | 1 | `[pendiente]` | `[pendiente]` | 20 / 0 |
| 20 × `prime_count` (`limit=250000`) | 2 | `[pendiente]` | `[pendiente]` | `[pendiente]` |
| 100 × `text_stats` (texto corto) | 1 | `[pendiente]` | `[pendiente]` | 100 / 0 |
| 100 × `text_stats` (texto corto) | 2 | `[pendiente]` | `[pendiente]` | `[pendiente]` |

### Experimento 2: Fallo controlado (`docker compose kill worker-1`)
* **Evidencia esperada:** el intento 1 figura tomado por `worker-1` sin confirmación; tras `[X]` segundos de *visibility timeout*, `worker-2` reclama la tarea y la completa en el intento 2 conservando el mismo `task_id`.
* **Logs y capturas completas:** ver [`experiments/02-controlled-failure.md`](experiments/02-controlled-failure.md).

### Qué permiten concluir estas mediciones
* **Cuándo ayuda distribuir:** en tareas intensivas en CPU (`prime_count`), agregar un segundo worker reduce notablemente el tiempo total al ejecutar cómputo en paralelo fuera del GIL.
* **Qué costo agrega:** en tareas muy rápidas (`text_stats`), el viaje de red HTTP + Redis + serialización domina el tiempo de respuesta, por lo que distribuir aporta poca o nula ganancia frente a un proceso único.
* **Resiliencia:** el sistema tolera la caída abrupta de un worker sin perder la tarea, a cambio de un tiempo de espera igual al *visibility timeout*.

---

## 5. Límites, tradeoffs y aspectos fuera de alcance

### Costos y tradeoffs asumidos
* **Entrega *at-least-once*:** si un worker completa el cálculo pero muere justo antes de enviar `XACK`, otro worker ejecutará la tarea una segunda vez. Como `prime_count` y `text_stats` son funciones puras (sin efectos secundarios externos), repetirlas es seguro.
* **Latencia de recuperación:** la detección de fallos depende de un timeout fijo (`VISIBILITY_TIMEOUT_MS`); un valor muy bajo provoca falsos reintentos en tareas lentas, y uno muy alto retrasa la recuperación.

### Fallos conocidos / puntos únicos de fallo
* **Redis como punto único de fallo (SPOF):** se usa una sola instancia de Redis en memoria (sin replicación ni cluster) para mantener el prototipo simple. Si Redis cae, la API responde `503` y el estado en memoria se pierde si no se habilita persistencia AOF.
* **Sin límite de tasa (rate limiting):** un cliente puede saturar la cola si envía miles de peticiones simultáneas.

### Fuera de alcance en este prototipo
* Autenticación, autorización y cifrado TLS entre servicios.
* Auto-escalado dinámico de workers (el número de workers se define manualmente con perfiles de Docker Compose).
* Paneles web de observabilidad (Prometheus/Grafana); las métricas se registran mediante logs estructurados y scripts en `experiments/`.

---

## 6. Documentación del repositorio

* [`architecture.md`](architecture.md): diagrama de componentes, contrato HTTP y recorrido paso a paso de una operación.
* [`decisions/`](decisions/): registros de decisiones técnicas (ADR) y análisis de la alternativa centralizada.
* [`experiments/`](experiments/): scripts de carga, configuraciones y observaciones registradas.
* [`tests/`](tests/): pruebas automatizadas reproducibles.
* [`AI_USAGE.md`](AI_USAGE.md): declaración breve del uso de IA, revisión y decisiones verificadas.
