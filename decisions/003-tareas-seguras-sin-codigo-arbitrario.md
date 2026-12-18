# ADR 003: Catálogo cerrado (allowlist) para evitar ejecución de código arbitrario

## Estado
Aceptado

## Contexto
Permitir que clientes envíen expresiones, scripts o funciones serializadas (`eval`, `exec`, `pickle`, comandos de shell) abre ejecución remota de código (RCE) y agotamiento de recursos en los workers.

## Decisión
Restringir la API y los workers a un catálogo cerrado de dos operaciones puras en `src/tasks.py`:
* `prime_count` con `limit` entero acotado ($1 \le \text{limit} \le 1{,}000{,}000$).
* `text_stats` con `text` acotado (máximo $10{,}000$ caracteres).

La validación se aplica en la frontera con Pydantic (`ConfigDict(extra="forbid")` y unión discriminada por `type`) y el worker despacha únicamente mediante el diccionario `SAFE_HANDLERS`.

## Consecuencias y tradeoffs
* **A favor:** superficie de ejecución arbitraria eliminada por diseño y consumo de memoria/CPU acotado por tarea.
* **En contra:** agregar un nuevo tipo de tarea requiere modificar código y redesplegar los contenedores.
