# user-management (EMB)

Microservicio de usuarios con control de acceso basado en roles: usuarios, roles, permisos y sus asignaciones. 21 operaciones. Reemplaza a news (2026-11-14), que se descartó porque su única operación de creación nunca respondía 2xx con valores generados del esquema.

## Origen

| Dato | Valor |
|---|---|
| Repositorio | https://github.com/WebFuzzing/Dataset (EvoMaster Benchmark, EMB; antes EMResearch/EMB), licencia Apache-2.0 |
| Versión | etiqueta `v4.3.0`, commit `915859080da033fc36feae54bab3ad4a7b04e872` |
| Módulo | `jdk_8_maven/cs/rest/original/user-management` |
| Compilación | `bash scripts/build_emb.sh` (Maven 3.9.9 y JDK 8 en la imagen `maven:3.9.9-eclipse-temurin-8`) |
| Imagen base | `amazoncorretto:8-alpine-jdk@sha256:556491ad849ff1a6051031146a81eab5b41b7257eba1a43a126884f746c2da23` |
| Base de datos | `mysql:8.0` (8.0.46), digest `sha256:7dcddc01f13bab2f15cde676d44d01f61fc9f99fe7785e86196dfc07d358ae2b`, datos en `tmpfs`, como en el EMB |
| URL base | `http://localhost:8082` |
| Especificación original | `swagger2.json` (Swagger 2.0), descargada de `http://localhost:8082/v2/api-docs` del contenedor |
| Especificación usada | `openapi.json` (OpenAPI 3.0.0), convertida con `swagger2openapi` 7.0.8 (`--patch`) en `node:20.18.1-alpine`; `openapi.yaml` es la misma en YAML, para el apéndice B |

El Dockerfile del EMB añade el agente de JaCoCo y un proxy mitmproxy; aquí se quitan porque el fuzzer trabaja como caja negra. H2 solo está como dependencia de pruebas, así que la API necesita MySQL.

## Levantar y reiniciar

```bash
docker compose up -d --build --wait
docker compose restart
```

MySQL guarda los datos en `tmpfs` y la API vuelve a cargar `schema.sql` y `data.sql` al arrancar, así que `restart` devuelve la API a su estado inicial.

## Grafo inferido por M1 y M2 (2026-11-14)

$|V| = 21$, $|E| = 19$, $\Delta_{\max} = 6$, 10 puntos de entrada.

| Tipo | Productoras (regla 3) | Consumidoras |
|---|---|---|
| `user` | `POST /users` (propiedad `id`) | 5 |
| `rol` | `POST /users/rbac/roles` (propiedad `id`) | 6 |
| `permission` | `POST` y `PUT /users/rbac/permissions` (propiedad `permission`) | 4 |
| `login`, `register` | `POST /login`, `POST /users/register` | 0 |

Springfox declara las respuestas con el tipo de medio `*/*`; desde el 2026-11-14 M1 lo acepta cuando no hay un tipo JSON explícito. Sin ese cambio no había productoras y la regla 3(b) tomaba `POST /users/{id}/roles/{roleId}`, que solo asigna un rol existente, como productora de `rol`.

## Observaciones

1. **Las rutas con `{permissionKey}` esperan la clave del permiso** (propiedad `permission`, p. ej. `LOGIN`), no su `id`. Verificado a mano: `GET /users/rbac/permissions/1` da 404 y `/LOGIN` da 200. Resuelto el 2026-11-14 con la preferencia por la propiedad con el nombre del tipo cuando el consumidor usa `<tipo>Key`, `Name` o `Code`.
2. **Ningún esquema declara propiedades obligatorias**, así que M5 envía `{}` en `POST /users` y `POST /users/rbac/permissions` y el servidor responde 400. Aun con todas las propiedades, los valores aleatorios no pasan las validaciones de negocio (política de contraseñas, formato de email, fecha `LocalDate`). `POST /users/rbac/roles` recibe una cadena y sí responde 2xx. Desde el 2026-11-14 M5 llena también las propiedades opcionales: `POST /users/rbac/permissions` ya responde 2xx, pero `POST /users` sigue fallando por la política de contraseñas.
3. Prueba de humo (300 solicitudes, semilla 1, con opcionales e identificador por clave): W-DFS obtiene 2xx en 13 operaciones, DFS en 11 y el aleatorio en 11. Las que no llegan a 2xx son `POST /login`, `POST /users` y `POST /users/register`, por la política de contraseñas. Es una comprobación del funcionamiento, no un resultado.
