# ADR 002: Distinción entre reintentos del cliente y reintentos internos por fallo

## Estado
Aceptado

## Contexto
En sistemas distribuidos, un mismo trabajo puede llegar repetido por dos razones distintas: el cliente reenvía su petición tras un timeout de red, o un worker muere antes de terminar y el sistema debe reejecutar la tarea.

## Decisión
Separar ambos mecanismos de forma explícita:
1. **Reintento del cliente (evitar tareas duplicadas):** aceptar la cabecera `Idempotency-Key` en `POST /tasks` y reservarla atómicamente con `SET NX` en Redis junto con el hash SHA-256 del payload. Si coincide, se devuelve el `task_id` existente (`200 OK`); si cambia el payload, se rechaza con `409 Conflict`.
2. **Reintento interno (tolerancia a fallos):** usar grupos de consumidores de Redis Streams con confirmación explícita (`XACK`) solo al finalizar. Los workers revisan periódicamente mensajes inactivos con `XAUTOCLAIM` tras `VISIBILITY_TIMEOUT_MS=10000` y limitan los reintentos a `MAX_ATTEMPTS=3`.

## Consecuencias y tradeoffs
* **Semántica *at-least-once*:** si un worker guarda el resultado y muere justo antes del `XACK`, otro worker puede reclamar el mensaje. Para mitigarlo, el worker verifica si el estado ya es `COMPLETED` o `FAILED` antes de volver a ejecutar.
* **Tiempo de recuperación ligado al timeout:** el failover no es instantáneo; espera al menos 10 segundos para evitar reclamar tareas lentas que siguen vivas.
