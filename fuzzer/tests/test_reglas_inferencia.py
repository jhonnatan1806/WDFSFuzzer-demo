"""Reglas 3a, 3b, identificador según el consumidor y cuerpos de formulario.

Cada especificación reproduce, en miniatura, el caso real que motivó la regla:
news del EMB (3a; API evaluada y descartada), features-service (3b y
formulario), Swagger Petstore (consumidor) y user-management (``*/*``).
"""

import random
import urllib.parse

from wdfs.graph import build
from wdfs.http import Request, Response, encode_body
from wdfs.mutator import BoundedStateMutator
from wdfs.oas_parser import (ID_WHOLE_BODY, MEDIA_FORM, MEDIA_JSON, parse,
                             path_id_source)
from wdfs.state import Registry

OK = {"description": "ok"}


def doc(paths, schemas=None):
    return {"openapi": "3.0.0", "info": {"title": "t", "version": "1"},
            "paths": paths, "components": {"schemas": schemas or {}}}


def json_resp(schema, status="200"):
    return {status: {"description": "ok", "content": {"application/json": {"schema": schema}}}}


PATH_ID = {"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}


def param(name):
    return {"name": name, "in": "path", "required": True, "schema": {"type": "string"}}


# -- Regla 3a: identificador escalar (caso news) ------------------------------

NEWS = doc({
    "/news": {"post": {"responses": json_resp({"type": "integer", "format": "int64"})}},
    "/news/{id}": {"parameters": [PATH_ID],
                   "get": {"responses": {"200": OK}},
                   "delete": {"responses": {"204": OK}}},
})


def test_regla3a_post_con_respuesta_escalar_produce():
    m = parse(NEWS)
    assert m.operation("POST /news").produces == {"new": ID_WHOLE_BODY}
    assert set(build(m).edges) == {("POST /news", "GET /news/{id}"),
                                   ("POST /news", "DELETE /news/{id}")}


def test_regla3a_no_aplica_a_put():
    d = doc({"/news": {"put": {"responses": json_resp({"type": "integer"})}},
             "/news/{id}": {"parameters": [PATH_ID], "get": {"responses": {"200": OK}}}})
    assert parse(d).operation("PUT /news").produces == {}


def test_regla3a_registra_el_cuerpo():
    m = parse(NEWS)
    op = m.operation("POST /news")
    reg = Registry()
    assert reg.apply(op, Request(op.key, "POST", op.path), Response(201, 7)) == []
    assert reg.ids("new") == [7]


def test_regla3a_cuerpo_no_escalar_falta():
    m = parse(NEWS)
    op = m.operation("POST /news")
    reg = Registry()
    assert reg.apply(op, Request(op.key, "POST", op.path), Response(201, {"x": 1})) == ["new"]
    assert reg.apply(op, Request(op.key, "POST", op.path), Response(201, True)) == ["new"]
    assert reg.ids("new") == []


# -- Regla 3b: identificador elegido por el cliente (caso features-service) ---

FEATURES = doc({
    "/products": {"get": {"responses": {"200": OK}}},
    "/products/{productName}": {
        "parameters": [param("productName")],
        "get": {"responses": {"200": OK}},
        "post": {"responses": {"default": OK}},
        "delete": {"responses": {"default": OK}}},
    "/products/{productName}/features/{featureName}": {
        "parameters": [param("productName"), param("featureName")],
        "post": {"requestBody": {"content": {MEDIA_FORM: {"schema": {
            "type": "object", "properties": {"description": {"type": "string"}}}}}},
            "responses": {"default": OK}},
        "put": {"responses": {"default": OK}}},
    "/products/{productName}/configurations/{c}/features/{featureName}": {
        "parameters": [param("productName"), param("c"), param("featureName")],
        "post": {"responses": {"default": OK}}},
})


def test_regla3b_produce_el_post_que_termina_en_el_parametro():
    m = parse(FEATURES)
    prod = m.operation("POST /products/{productName}")
    assert prod.produces == {"product": path_id_source("productName")}
    assert prod.C == frozenset()  # deja de consumir lo que produce


def test_regla3b_desempate_por_plantilla_mas_corta():
    m = parse(FEATURES)
    corto = m.operation("POST /products/{productName}/features/{featureName}")
    largo = m.operation("POST /products/{productName}/configurations/{c}/features/{featureName}")
    assert corto.produces == {"featur": path_id_source("featureName")}
    assert corto.C == {"product"}
    assert largo.produces == {}
    assert "featur" in largo.C


def test_regla3b_no_aplica_si_ya_hay_productor():
    d = doc({"/pets": {"post": {"responses": json_resp({"type": "object",
                                                         "properties": {"id": {"type": "integer"}}})}},
             "/pets/{petId}": {"parameters": [param("petId")],
                               "post": {"responses": {"200": OK}}}})
    m = parse(d)
    assert m.operation("POST /pets").produces == {"pet": "id"}
    assert m.operation("POST /pets/{petId}").produces == {}


def test_regla3b_registra_el_valor_enviado():
    m = parse(FEATURES)
    op = m.operation("POST /products/{productName}")
    req = Request(op.key, "POST", op.path, path_params={"productName": "P1"})
    reg = Registry()
    assert reg.apply(op, req, Response(201, None)) == []
    assert reg.ids("product") == ["P1"]


def test_regla3b_solicitud_nominal_genera_el_identificador():
    m = parse(FEATURES)
    mut = BoundedStateMutator(m.resolver, random.Random(1))
    req = mut.nominal(m.operation("POST /products/{productName}"), Registry())
    assert isinstance(req.path_params["productName"], str)
    assert req.refs == {}


# -- Identificador según el consumidor (caso Petstore /user/{username}) ------

USER = {"type": "object", "properties": {"id": {"type": "integer"}, "username": {"type": "string"}}}
PETSTORE = doc({
    "/user": {"post": {"responses": json_resp({"$ref": "#/components/schemas/User"})}},
    "/user/{username}": {"parameters": [param("username")], "get": {"responses": {"200": OK}}},
}, {"User": USER})


def test_identificador_segun_el_consumidor():
    assert parse(PETSTORE).operation("POST /user").produces == {"user": "username"}


def test_sin_coincidencia_se_mantiene_id():
    d = doc({"/user": {"post": {"responses": json_resp({"$ref": "#/components/schemas/User"})}},
             "/user/{userId}": {"parameters": [param("userId")], "get": {"responses": {"200": OK}}}},
            {"User": USER})
    assert parse(d).operation("POST /user").produces == {"user": "id"}


# -- Cuerpos de formulario ----------------------------------------------------


def test_cuerpo_de_formulario():
    m = parse(FEATURES)
    op = m.operation("POST /products/{productName}/features/{featureName}")
    assert op.request_media == MEDIA_FORM
    assert op.request_schema is not None
    assert m.operation("GET /products").request_media == MEDIA_JSON


def test_nominal_conserva_el_tipo_de_medio():
    m = parse(FEATURES)
    reg = Registry()
    reg.apply(m.operation("POST /products/{productName}"),
              Request("", "POST", "", path_params={"productName": "P1"}), Response(201))
    mut = BoundedStateMutator(m.resolver, random.Random(1))
    req = mut.nominal(m.operation("POST /products/{productName}/features/{featureName}"), reg)
    assert req.media == MEDIA_FORM and req.has_body


def test_codificacion_de_formulario():
    req = Request("k", "POST", "/x", body={"a": "x y", "b": None, "c": True, "d": [1]},
                  has_body=True, media=MEDIA_FORM)
    data, ctype = encode_body(req)
    assert ctype == MEDIA_FORM
    assert urllib.parse.parse_qs(data.decode(), keep_blank_values=True) == {
        "a": ["x y"], "b": [""], "c": ["true"], "d": ["[1]"]}


def test_codificacion_json_sin_cambios():
    data, ctype = encode_body(Request("k", "POST", "/x", body={"a": 1}, has_body=True))
    assert (data, ctype) == (b'{"a": 1}', MEDIA_JSON)


# -- Tipo de medio */* (caso user-management, generado por Springfox) --------


def test_respuesta_con_comodin_se_lee_como_json():
    d = doc({"/roles": {"post": {"responses": {"200": {"description": "ok", "content": {
                 "*/*": {"schema": {"type": "object", "properties": {"id": {"type": "integer"}}}}}}}}},
             "/roles/{roleId}": {"parameters": [param("roleId")], "get": {"responses": {"200": OK}}}})
    m = parse(d)
    assert m.operation("POST /roles").produces == {"rol": "id"}


def test_json_explicito_tiene_prioridad_sobre_comodin():
    d = doc({"/roles": {"post": {"responses": {"200": {"description": "ok", "content": {
                 "*/*": {"schema": {"type": "string"}},
                 "application/json": {"schema": {"type": "object",
                                                 "properties": {"roleId": {"type": "integer"}}}}}}}}},
             "/roles/{roleId}": {"parameters": [param("roleId")], "get": {"responses": {"200": OK}}}})
    assert parse(d).operation("POST /roles").produces == {"rol": "roleId"}


# -- Identificador por clave (caso user-management /permissions/{permissionKey})


PERM = {"type": "object", "properties": {"id": {"type": "integer"}, "permission": {"type": "string"},
                                         "note": {"type": "string"}}}


def test_identificador_por_clave():
    d = doc({"/permissions": {"post": {"responses": json_resp({"$ref": "#/components/schemas/P"})}},
             "/permissions/{permissionKey}": {"parameters": [param("permissionKey")],
                                              "get": {"responses": {"200": OK}}}}, {"P": PERM})
    assert parse(d).operation("POST /permissions").produces == {"permission": "permission"}


def test_parametro_id_no_activa_la_regla_de_clave():
    role = {"type": "object", "properties": {"id": {"type": "integer"}, "role": {"type": "string"}}}
    d = doc({"/roles": {"post": {"responses": json_resp({"$ref": "#/components/schemas/R"})}},
             "/roles/{roleId}": {"parameters": [param("roleId")], "get": {"responses": {"200": OK}}}},
            {"R": role})
    assert parse(d).operation("POST /roles").produces == {"rol": "id"}


def test_is_key_param():
    from wdfs.oas_parser import is_key_param
    assert is_key_param("permissionKey", "permission")
    assert is_key_param("product_name", "product")
    assert is_key_param("countryCode", "country")
    assert not is_key_param("permissionId", "permission")
    assert not is_key_param("key", "permission")
    assert not is_key_param("roleKey", "permission")
