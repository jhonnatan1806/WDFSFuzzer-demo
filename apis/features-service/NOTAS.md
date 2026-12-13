# features-service (EMB)

Servicio de gestión de modelos de características (productos, características, configuraciones y restricciones entre características). 18 operaciones.

## Origen

| Dato | Valor |
|---|---|
| Repositorio | https://github.com/WebFuzzing/Dataset (EvoMaster Benchmark, EMB; antes EMResearch/EMB), licencia Apache-2.0 |
| Versión | etiqueta `v4.3.0`, commit `915859080da033fc36feae54bab3ad4a7b04e872` |
| Módulo | `jdk_8_maven/cs/rest/original/features-service` |
| Compilación | `bash scripts/build_emb.sh` (Maven 3.9.9 y JDK 8 en la imagen `maven:3.9.9-eclipse-temurin-8`) |
| Imagen base | `amazoncorretto:8-alpine-jdk@sha256:556491ad849ff1a6051031146a81eab5b41b7257eba1a43a126884f746c2da23` |
| URL base | `http://localhost:8081` |
| Especificación original | `swagger2.json` (Swagger 2.0), descargada de `http://localhost:8081/swagger.json` del contenedor |
| Especificación usada | `openapi.json` (OpenAPI 3.0.0), convertida con `swagger2openapi` 7.0.8 (`--patch`) en `node:20.18.1-alpine`; `openapi.yaml` es la misma en YAML, para el apéndice B |

El Dockerfile del EMB añade el agente de JaCoCo y un proxy mitmproxy; aquí se quitan porque el fuzzer trabaja como caja negra y no mide cobertura de código.

## Levantar y reiniciar

```bash
docker compose up -d --build --wait
docker compose restart
```

Los datos viven en memoria (H2), así que `restart` devuelve la API a su estado inicial.

## Grafo inferido por M1 y M2

Con las reglas originales de la sección 4.3 el grafo quedaba con $|E| = 0$: los recursos se crean con `POST /products/{productName}` y rutas similares, el cliente elige el identificador en la ruta y la respuesta no tiene esquema. Desde el 2026-11-14 la variante 3(b) (identificador elegido por el cliente) cubre ese caso.

Grafo actual: $|V| = 18$, $|E| = 25$, $\Delta_{\max} = 16$, 2 puntos de entrada.

| Tipo | Productora (regla 3(b)) | Consumidoras |
|---|---|---|
| `product` | `POST /products/{productName}` | 16 |
| `configuration` | `POST /products/{productName}/configurations/{configurationName}` | 5 |
| `featur` | `POST /products/{productName}/features/{featureName}` | 4 |
| `constraint` | ninguna | 1 |

Las claves `featur` y similares son la normalización de la sección 4.3 (se quita la `e` final), no un error.

## Observaciones

1. Las operaciones que crean características reciben `description` en un cuerpo `application/x-www-form-urlencoded`; M1 y M5 lo soportan desde el 2026-11-14. Verificado a mano: con `description=x` responde 201.
2. `DELETE /products/{productName}/constraints/{constraintId}` nunca es admisible: `POST .../constraints/requires` y `.../excludes` no devuelven el identificador de la restricción.
3. Prueba de humo (300 solicitudes, semilla 1): W-DFS obtiene respuestas 2xx en 17 de las 18 operaciones. Es una comprobación del funcionamiento, no un resultado.
