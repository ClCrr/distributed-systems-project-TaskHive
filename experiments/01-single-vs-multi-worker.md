# Experimento 01: 1 Worker vs. 2 Workers

## Objetivo
Medir cuándo la distribución en múltiples trabajadores mejora el rendimiento y qué costo agrega en tareas ligeras.

## Configuración reproducible
* **Entorno:** `[Sistema operativo, CPU asignadas a Docker, RAM]`
* **Carga A (CPU-bound):** 20 tareas `prime_count` con `limit=250000`.
* **Carga B (Ligera):** 100 tareas `text_stats` con texto corto (~250 caracteres).
* **Comandos ejecutados:**
  ```bash
  make bench-single
  make bench-multi
  ```

## Resultados observados

| Carga | Escenario | Tiempo total (s) | Throughput (tareas/s) | p50 (ms) | p95 (ms) | Distribución (w1 / w2) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| 20 x prime_count (limit=250000) | single | `[ ]` | `[ ]` | `[ ]` | `[ ]` | `20 / 0` |
| 20 x prime_count (limit=250000) | multi | `[ ]` | `[ ]` | `[ ]` | `[ ]` | `[ ] / [ ]` |
| 100 x text_stats (texto corto) | single | `[ ]` | `[ ]` | `[ ]` | `[ ]` | `100 / 0` |
| 100 x text_stats (texto corto) | multi | `[ ]` | `[ ]` | `[ ]` | `[ ]` | `[ ] / [ ]` |

## Observaciones y conclusión
* **Carga A (`prime_count`):** `[Registrar factor de aceleración = tiempo_single / tiempo_multi]` — La distribución ayuda porque el cómputo CPU-bound se ejecuta en paralelo fuera del GIL de Python.
* **Carga B (`text_stats`):** `[Registrar diferencia]` — El costo fijo de red (HTTP + Redis + serialización JSON) domina sobre el tiempo de cálculo, por lo que agregar otro worker aporta poca o nula ganancia.
