# Declaración de uso de IA

## Herramienta utilizada
* **Modelo / Asistente:** Gemini.

## Apoyo recibido
* Diseño inicial de la arquitectura minimalista (FastAPI + Redis Streams + workers en Python) y perfiles de Docker Compose (`single` vs. `multi`).
* Estructura base de los contratos HTTP, mecanismo de idempotencia (`Idempotency-Key` + `SET NX`) y recuperación de mensajes con `XAUTOCLAIM`.
* Borradores iniciales de documentación (`README.md`, `architecture.md` y ADRs en `decisions/`).

## Revisión, verificación y decisiones propias
* Revisión y ajuste de todos los archivos de código (`src/tasks.py`, `src/api.py`, `src/worker.py`) y configuración de contenedores para asegurar simplicidad y reproducibilidad en el entorno local.
* Ejecución directa de pruebas automatizadas (`make test`) y validación manual de contratos de error (`422`, `409`, `404`).
* Ejecución real de los experimentos de rendimiento (1 worker vs. 2 workers) y del fallo controlado (`make kill-worker1`), registrando las métricas y logs propios en `experiments/`.
