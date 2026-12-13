# WDFS-RESTFuzzer

*Fuzzer* de caja negra para APIs REST descritas con OpenAPI 3 que busca solicitudes que provoquen respuestas `HTTP 500` (excepciones no controladas en el servidor).

La herramienta lee la especificación OpenAPI, infiere qué operaciones producen los identificadores que otras consumen y construye un grafo de dependencias productor-consumidor. Ese grafo se recorre con una búsqueda en profundidad ponderada (W-DFS): en cada paso se elige la operación siguiente con una función de prioridad que combina cuatro términos, el potencial de habilitar otras operaciones (H), el éxito nominal observado en el contexto actual (F), la novedad (N) y la penalización de las operaciones `DELETE` (R). Los identificadores que devuelve el servidor se guardan en un registro para usarlos en las solicitudes siguientes y, en cada visita a una operación aceptada, se envía un número acotado de variantes mutadas. Cada respuesta `HTTP 500` se agrupa por su firma de fallo, el par (operación, origen).

Este repositorio acompaña al proyecto de investigación *Fuzzing guiado por estados mediante búsqueda en profundidad ponderada para la detección de excepciones no controladas (HTTP 500) en APIs REST descritas con OpenAPI*, de la Escuela Profesional de Ciencia de la Computación de la Universidad Nacional de Ingeniería (Lima, Perú). Contiene el código de la herramienta, las APIs bajo prueba, las configuraciones y los resultados de todas las campañas.

## Contenido

```
.
├── fuzzer/
│   ├── wdfs/              herramienta (módulos M1 a M6)
│   ├── baselines/         fuzzer aleatorio usado como estrategia de comparación
│   ├── tests/             pruebas unitarias (pytest)
│   └── requirements.txt   versiones fijadas
├── apis/                  APIs bajo prueba: especificación, Docker y notas de cada una
├── configs/               parámetros de las campañas
├── scripts/               compilación de las APIs y lanzadores de campañas
└── resultados/
    ├── crudos/            salida de cada campaña, sin editar
    └── procesados/        tablas con las métricas y las comparaciones
```

| Módulo | Clase | Función |
|---|---|---|
| M1 | `OASParser` | Lee la especificación e infiere los tipos que cada operación consume, produce y elimina |
| M2 | `DependencyGraphBuilder` | Construye el grafo de dependencias |
| M3 | `RuntimeStateStore` | Mantiene el registro de identificadores y la rehidratación de prefijos |
| M4 | `WeightedDFSExplorer` | Recorre el grafo con W-DFS (o con DFS no ponderada, con un orden fijo) |
| M5 | `BoundedStateMutator` | Genera la solicitud nominal y sus variantes mutadas |
| M6 | `FaultOracleLogger` | Controla el presupuesto, escribe la traza y registra las firmas de fallo |

## APIs bajo prueba

| API | Origen | Operaciones | Uso |
|---|---|---|---|
| Swagger Petstore 1.0.29 | [swagger-api/swagger-petstore](https://github.com/swagger-api/swagger-petstore) | 19 | Campaña piloto (calibración de parámetros) |
| features-service | EvoMaster Benchmark 4.3.0, [WebFuzzing/Dataset](https://github.com/WebFuzzing/Dataset) | 18 | Evaluación |
| user-management | EvoMaster Benchmark 4.3.0, [WebFuzzing/Dataset](https://github.com/WebFuzzing/Dataset) | 21 | Evaluación |

Petstore se usa solo para calibrar los parámetros, de modo que estos no se ajustan con las mismas APIs con las que después se comparan las estrategias. Las especificaciones de las dos APIs del EvoMaster Benchmark se convirtieron de Swagger 2.0 a OpenAPI 3.0 con swagger2openapi 7.0.8. Cada carpeta de `apis/` incluye un `NOTAS.md` con la versión exacta, la imagen de Docker y el grafo inferido.

## Requisitos

- Python 3.11 o posterior (probado con 3.12.10).
- Docker, para ejecutar las APIs bajo prueba.
- Git y Bash, para compilar las APIs del EvoMaster Benchmark.

## Instalación y pruebas

Desde la raíz del repositorio:

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r fuzzer/requirements.txt
cd fuzzer && ../.venv/Scripts/python -m pytest
```

En Linux o macOS, `.venv/Scripts/python` se reemplaza por `.venv/bin/python`.

## Uso

Cada campaña se define con un JSON de `configs/`. Las rutas relativas se resuelven desde ese archivo:

```json
{
  "spec": "../apis/features-service/openapi.json",
  "base_url": "http://localhost:8081",
  "strategy": "wdfs",
  "B": 2000, "L_max": 5, "K_mut": 5,
  "alpha": 0.4, "beta": 0.3, "gamma": 0.2, "delta": 0.1
}
```

`strategy` puede ser `wdfs`, `dfs` (DFS no ponderada) o `random` (este último ignora los coeficientes). `B` es el presupuesto de solicitudes, `L_max` la profundidad máxima de una secuencia y `K_mut` el número máximo de variantes mutadas por visita a una operación aceptada. Cualquier clave se puede sobrescribir por línea de comandos:

```bash
cd fuzzer && ../.venv/Scripts/python -m wdfs.run --config ../configs/features-service.json --seed 1 --out ../resultados/crudos/prueba/s01
```

Para ver el grafo que se infiere de una especificación (operaciones, aristas y grado de salida máximo):

```bash
cd fuzzer && ../.venv/Scripts/python -m wdfs.graph ../apis/petstore/openapi.yaml
```

### Salida de una campaña

| Archivo | Contenido |
|---|---|
| `traza.jsonl` | Una línea por solicitud: índice, tipo (`exp`, `mut`, `reh`), operación, profundidad, código de estado, tiempo y origen |
| `fallos.json` | Un objeto por firma de fallo: primera aparición, secuencia, solicitud, respuesta y número de ocurrencias |
| `eventos.json` | Eventos que no son solicitudes, como una rehidratación fallida |
| `campania.json` | Parámetros de la campaña, solicitudes enviadas y número de fallos únicos |

Un error de red o un tiempo de espera agotado se registra con código de estado `0` y cuenta en el presupuesto.

## Reproducción de los experimentos

1. Compilar las APIs del EvoMaster Benchmark con `bash scripts/build_emb.sh` y construir sus imágenes con `docker compose build` en `apis/features-service/` y en `apis/user-management/`.
2. Ejecutar las campañas:

   ```bash
   .venv/Scripts/python scripts/campanias.py principal
   .venv/Scripts/python scripts/campanias.py sensibilidad
   ```

   `principal` ejecuta W-DFS, DFS no ponderada y el *fuzzer* aleatorio en las dos APIs de evaluación con las semillas 1 a 30 (180 campañas). `sensibilidad` ejecuta W-DFS con pesos iguales y con la ablación de un coeficiente a la vez, con las semillas 1 a 10 (100 campañas). Todas usan B = 2000, L_max = 5 y K_mut = 5. El lanzador reinicia la API antes de cada campaña y omite las que ya tienen resultados, así que se puede interrumpir y reanudar.

Los resultados crudos de las 280 campañas están en `resultados/crudos/`, con la traza de cada una comprimida (`traza.jsonl.gz`), y las tablas con las métricas por campaña, los resúmenes por API y estrategia, las comparaciones por cuartiles y el catálogo de firmas de fallo están en `resultados/procesados/`. Los tiempos dependen del equipo; el resto de las métricas depende solo de la semilla y de las respuestas del servicio. La calibración en Petstore se describe en `resultados/procesados/piloto/README.md` y se ejecuta con `scripts/piloto.py`.

## Entorno de los experimentos

Windows 11, Python 3.12.10 y Docker Desktop con el motor 29.9.3.
