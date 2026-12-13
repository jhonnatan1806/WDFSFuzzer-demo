from pathlib import Path

import pytest

from wdfs.naming import type_key
from wdfs.oas_parser import Binding, SpecError, parse

SPEC = Path(__file__).parent / "specs" / "banco_mini.yaml"

CLIENTE, CUENTA, TRANS, CATEG = (type_key(t) for t in ("cliente", "cuenta", "transaccion", "categoria"))


@pytest.fixture(scope="module")
def model():
    return parse(SPEC)


def sets(model, key):
    op = model.operation(key)
    return set(op.C), set(op.P), set(op.X)


def test_operaciones_en_orden_del_documento(model):
    assert [op.key for op in model.operations] == [
        "GET /salud",
        "GET /clientes",
        "POST /clientes",
        "GET /clientes/{clienteId}",
        "PUT /clientes/{clienteId}",
        "DELETE /clientes/{clienteId}",
        "POST /clientes/{clienteId}/cuentas",
        "GET /cuentas/{cuentaId}",
        "POST /transacciones",
        "GET /transacciones/{transaccionId}",
        "POST /categorias",
    ]


def test_regla1_tipos(model):
    assert model.types == {CLIENTE, CUENTA, TRANS, CATEG}


def test_conjuntos_C_P_X(model):
    assert sets(model, "GET /salud") == (set(), set(), set())
    assert sets(model, "GET /clientes") == (set(), set(), set())
    assert sets(model, "POST /clientes") == (set(), {CLIENTE}, set())
    assert sets(model, "GET /clientes/{clienteId}") == ({CLIENTE}, set(), set())
    # PUT no termina en segmento fijo: no produce.
    assert sets(model, "PUT /clientes/{clienteId}") == ({CLIENTE}, set(), set())
    assert sets(model, "DELETE /clientes/{clienteId}") == ({CLIENTE}, set(), {CLIENTE})
    assert sets(model, "POST /clientes/{clienteId}/cuentas") == ({CLIENTE}, {CUENTA}, set())
    assert sets(model, "GET /cuentas/{cuentaId}") == ({CUENTA}, set(), set())
    assert sets(model, "POST /transacciones") == ({CUENTA}, {TRANS}, set())
    assert sets(model, "GET /transacciones/{transaccionId}") == ({TRANS}, set(), set())
    # Ejemplo del capítulo de la propuesta: consume y produce su propio tipo.
    assert sets(model, "POST /categorias") == ({CATEG}, {CATEG}, set())


def test_X_subconjunto_de_C(model):
    for op in model.operations:
        assert op.X <= op.C


def test_operaciones_seguras_no_producen(model):
    for op in model.operations:
        if op.is_safe:
            assert not op.P and not op.X


def test_bindings(model):
    assert model.operation("GET /clientes/{clienteId}").consumes[CLIENTE] == [Binding("path", "clienteId")]
    assert model.operation("POST /transacciones").consumes[CUENTA] == [Binding("body", "cuenta_id")]
    # referenciaId no es obligatoria ni corresponde a un tipo: no se consume.
    assert set(model.operation("POST /transacciones").consumes) == {CUENTA}


def test_campo_identificador(model):
    assert model.operation("POST /clientes").produces[CLIENTE] == "id"  # vía allOf
    assert model.operation("POST /clientes/{clienteId}/cuentas").produces[CUENTA] == "cuentaId"
    # Con "id" y "transaccionId" se prefiere el específico.
    assert model.operation("POST /transacciones").produces[TRANS] == "transaccionId"


def test_parametros_a_nivel_de_ruta(model):
    op = model.operation("DELETE /clientes/{clienteId}")
    assert [p["name"] for p in op.parameters] == ["clienteId"]


def test_rechaza_swagger2():
    with pytest.raises(SpecError):
        parse({"swagger": "2.0", "paths": {}})


def test_rechaza_ciclo_de_referencias():
    doc = {
        "openapi": "3.0.0",
        "paths": {"/a": {"$ref": "#/x/b"}},
        "x": {"b": {"$ref": "#/paths/~1a"}},
    }
    with pytest.raises(SpecError):
        parse(doc)


def test_delete_sin_segmento_previo_no_elimina():
    doc = {"openapi": "3.1.0", "paths": {"/{id}": {"delete": {"responses": {"204": {"description": "x"}}}}}}
    op = parse(doc).operations[0]
    assert not op.X and not op.C
