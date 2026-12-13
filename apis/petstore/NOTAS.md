# Swagger Petstore v3

## Origen

| Dato | Valor |
|---|---|
| Repositorio | https://github.com/swagger-api/swagger-petstore (licencia Apache-2.0) |
| Versión | 1.0.29, etiqueta `swagger-petstore-v3-1.0.29`, commit `86a9c7ee6b97467e8c11b9835507db2e77812b97` |
| Imagen | `swaggerapi/petstore3:1.0.29`, digest `sha256:97e5aa178dd4d160af9e31a900a685a943cd715cab7ba6ca6377fe976e95d1cf` |
| Especificación | `openapi.json`, descargada de `http://localhost:8080/api/v3/openapi.json` del contenedor (OpenAPI 3.0.4) |
| URL base | `http://localhost:8080/api/v3` |
| Uso en el proyecto | Campaña piloto (calibración de $B$, $L_{\max}$ y coeficientes de $W$). Es pequeña y no basta para las conclusiones. |

## Levantar y reiniciar

```bash
docker compose up -d --wait
docker compose restart
```

Los datos se guardan en memoria, así que `restart` devuelve la API a su estado inicial (verificado: `GET /store/inventory` vuelve a `{"approved":50,"placed":100,"delivered":50}`). No hace falta borrar volúmenes.

## Grafo de dependencias inferido por M1 y M2

Salida de `python -m wdfs.graph ../apis/petstore/openapi.json`: $|V| = 19$, $|E| = 13$, $\Delta_{\max} = 4$, 10 puntos de entrada ($C(r) = \emptyset$).

| Tipo | Productores | Consumidores |
|---|---|---|
| `pet` | `POST /pet`, `PUT /pet` | `GET`, `POST` y `DELETE /pet/{petId}`, `POST /pet/{petId}/uploadImage` |
| `order` | `POST /store/order` | `GET` y `DELETE /store/order/{orderId}` |
| `user` | `POST /user` | `GET`, `PUT` y `DELETE /user/{username}` |

## Observaciones de la prueba de humo (2026-11-14)

Corridas de 300 solicitudes por estrategia con una semilla. Sirven solo para comprobar que la cadena funciona, no como resultados.

1. **`POST /pet` sin `id` responde 500.** La especificación no declara `id` como obligatorio, pero el servidor falla si falta. Reproducido a mano con `curl` sobre la API recién reiniciada; con `"id": 77` responde 200. Con la versión inicial de M5, que generaba solo las propiedades obligatorias, la solicitud nominal de `POST /pet` (y la de `PUT /pet`) fallaba siempre. Desde el 2026-11-14 M5 llena también las opcionales y el subárbol de `pet` se alcanza; el 500 sigue siendo un fallo real que puede aparecer en una variante que quite `id`.
2. **El identificador de `user` no es `id`.** Con la regla original se capturaba `id = 0` y `GET /user/0` respondía 500. Resuelto el 2026-11-14 con la preferencia por la propiedad que coincide con el parámetro consumidor: ahora se captura `username`.
3. **`POST /user/createWithList` produce el tipo `createwithlist`** en vez de `user`, por la regla 1. No tiene consumidoras, así que no agrega aristas; se deja así.
4. El servidor no escribe la traza de la excepción en su salida estándar; solo devuelve un identificador en el cuerpo. La verificación manual de los HTTP 500 se hace reproduciendo la solicitud.

