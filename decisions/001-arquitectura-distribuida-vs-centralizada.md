# ADR 001: Separación API + Redis Streams + Workers frente a un proceso centralizado

## Estado
Aceptado

## Contexto
TaskHive debe procesar tareas mixtas (cómputo CPU-bound en `prime_count` y texto ligero en `text_stats`), registrar qué trabajador atendió cada tarea y recuperarse si un trabajador falla durante la ejecución.

## Alternativa centralizada considerada
Un único contenedor FastAPI ejecutando tareas con `BackgroundTasks` o hilos en memoria y guardando resultados en SQLite local.
* **Ventajas:** cero saltos de red internos, un solo contenedor y depuración inmediata.
* **Limitaciones:** el GIL de Python impide aprovechar varios núcleos en `prime_count` dentro del mismo proceso; una caída del contenedor pierde todas las tareas en curso; no existe aislamiento entre recepción HTTP y cómputo.

## Decisión
Separar el sistema en tres servicios sobre Docker Compose: `api` (FastAPI), `redis` (broker y estado usando Redis Streams) y trabajadores independientes (`worker-1` por defecto, `worker-2` en el perfil `multi`).

## Consecuencias y tradeoffs
* **A favor:** paralelismo real en CPU-bound al correr workers en procesos/contenedores separados, recuperación de tareas huérfanas tras la caída de un worker y comparación directa 1 vs. 2 workers con perfiles de Compose.
* **En contra:** agrega latencia fija de red y serialización JSON (visible en tareas cortas como `text_stats`) y convierte a Redis en un punto único de fallo en este prototipo.
