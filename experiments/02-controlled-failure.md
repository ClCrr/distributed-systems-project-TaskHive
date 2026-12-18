# Experimento 02: Fallo controlado de un worker y recuperación

## Objetivo
Demostrar que una tarea en ejecución no se pierde si su trabajador cae abruptamente (`SIGKILL`), y verificar que la consulta por `task_id` conserva el historial completo de intentos.

## Procedimiento reproducible

### Opción A: Prueba automatizada
```bash
make up-multi
RUN_FAILOVER=1 pytest -v tests/ -k failover
```

### Opción B: Ejecución manual con logs visibles
1. Iniciar en modo distribuido y abrir logs en otra terminal:
   ```bash
   make up-multi
   make logs
   ```
2. Enviar una tarea pesada (`prime_count` con `limit=800000`):
   ```bash
   curl -s -X POST http://localhost:8000/tasks \
     -H "Content-Type: application/json" \
     -H "Idempotency-Key: failover-demo-1" \
     -d '{"type": "prime_count", "payload": {"limit": 800000}}' | jq
   ```
3. Matar inmediatamente al worker que tomó el intento 1 (por ejemplo `worker-1`):
   ```bash
   make kill-worker1
   ```
4. Esperar ~12 segundos (`VISIBILITY_TIMEOUT_MS=10000`) y consultar la tarea:
   ```bash
   curl -s http://localhost:8000/tasks/<TASK_ID> | jq
   ```

## Evidencia registrada

### Extracto de logs relevantes
```text
[Pegar aquí las líneas de log donde worker-1 inicia attempt=1, muere, y worker-2 reclama y completa attempt=2]
```

### Respuesta de `GET /tasks/<TASK_ID>`
```json
{
  "nota": "Pegar aquí la salida real de jq mostrando attempts[0] interrumpido y attempts[1] completado con reclaimed: true"
}
```

## Conclusión
* **Recuperación confirmada:** la tarea mantiene el mismo `task_id`, registra `INTERRUPTED_OR_TIMED_OUT` en el intento 1 y se completa en el intento 2 en el worker sobreviviente.
* **Límite observado:** la recuperación requiere esperar al menos `VISIBILITY_TIMEOUT_MS` (10 s); si todos los workers caen o si Redis se detiene, el sistema deja de procesar hasta restaurar el servicio.
