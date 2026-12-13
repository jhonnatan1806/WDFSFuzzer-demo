import copy
import random
from pathlib import Path

import pytest

from wdfs.mutator import (FUERA_DE_DOMINIO, FUERA_DE_LIMITE, NULO, TIPO_INCOMPATIBLE, VACIO,
                          BoundedStateMutator, interleave)
from wdfs.naming import type_key
from wdfs.oas_parser import parse
from wdfs.state import Registry

SPEC = Path(__file__).parent / "specs" / "banco_mini.yaml"
CLIENTE, CUENTA = type_key("cliente"), type_key("cuenta")


@pytest.fixture(scope="module")
def model():
    return parse(SPEC)


def m5(model, seed=1, k=5):
    return BoundedStateMutator(model.resolver, random.Random(seed), k)


def registry(**ids):
    reg = Registry()
    for tau, values in ids.items():
        reg._ids[tau] = list(values)
    return reg


def test_interleave():
    assert interleave([[1, 2, 3], ["a"], [10, 20]]) == [1, "a", 10, 2, 20, 3]
    assert interleave([]) == []


def test_lista_de_variantes_intercalada(model):
    op = model.operation("POST /transacciones")
    lam = [(p.name, c, v) for p, c, v in m5(model).variant_list(op)]
    assert lam == [
        ("monto", FUERA_DE_LIMITE, 0),
        ("referenciaId", NULO, None),
        ("monto", FUERA_DE_LIMITE, -1),
        ("referenciaId", TIPO_INCOMPATIBLE, 12345),
        ("monto", FUERA_DE_LIMITE, pytest.approx(-0.99)),
        ("referenciaId", VACIO, ""),
        ("monto", NULO, None),
        ("monto", TIPO_INCOMPATIBLE, "abc"),
    ]


def test_referencias_no_son_mutables(model):
    op = model.operation("POST /transacciones")
    assert "cuenta_id" not in [p.name for p in m5(model).mutable_params(op)]
    op = model.operation("GET /clientes/{clienteId}")
    assert m5(model).mutable_params(op) == []


def test_enum_fuera_de_dominio(model):
    op = model.operation("POST /clientes/{clienteId}/cuentas")
    cats = [c for _, c, _ in m5(model).variant_list(op)]
    assert cats == [NULO, TIPO_INCOMPATIBLE, VACIO, FUERA_DE_DOMINIO]


def test_solicitud_nominal(model):
    mut = m5(model)
    reg = registry(**{CLIENTE: [3, 9], CUENTA: [42]})
    req = mut.nominal(model.operation("POST /transacciones"), reg)
    assert req.body["cuenta_id"] == 42 and req.refs == {CUENTA: 42}
    assert req.body["monto"] >= 0.01
    assert isinstance(req.body["referenciaId"], str)  # las opcionales también se llenan
    req = mut.nominal(model.operation("GET /clientes/{clienteId}"), reg)
    assert req.path() == "/clientes/9"  # último identificador
    req = mut.nominal(model.operation("GET /clientes"), reg)
    assert req.query == {} and not req.has_body
    req = mut.nominal(model.operation("POST /clientes"), reg)
    assert isinstance(req.body["nombre"], str) and len(req.body["nombre"]) >= 1
    req = mut.nominal(model.operation("POST /clientes/{clienteId}/cuentas"), reg)
    assert req.body["moneda"] in ("PEN", "USD")


def test_semilla_reproducible(model):
    op = model.operation("POST /clientes")
    a = m5(model, seed=7).nominal(op, Registry()).body
    b = m5(model, seed=7).nominal(op, Registry()).body
    assert a == b


def test_cursor_recorre_ventanas(model):
    mut = m5(model, k=5)
    op = model.operation("POST /transacciones")
    reg = registry(**{CUENTA: [1]})
    req = mut.nominal(op, reg)
    lam = mut.variant_list(op)
    first = mut.next_variants(op, req, remaining=100)
    assert [v.origin for _, v in first] == [(p.name, c) for p, c, _ in lam[0:5]]
    assert mut.cursor[op.key] == 5
    second = mut.next_variants(op, req, remaining=100)
    assert [v.origin for _, v in second] == [(p.name, c) for p, c, _ in lam[5:8] + lam[0:2]]
    assert mut.cursor[op.key] == 2


def test_variante_cambia_un_solo_parametro(model):
    mut = m5(model)
    op = model.operation("POST /transacciones")
    req = mut.nominal(op, registry(**{CUENTA: [1]}))
    original = copy.deepcopy(req.body)
    for vreq, var in mut.next_variants(op, req, remaining=100):
        changed = {k for k in set(vreq.body) | set(req.body) if vreq.body.get(k, "∅") != req.body.get(k, "∅")}
        assert changed == {var.param.name}
        assert vreq.body["cuenta_id"] == 1 and vreq.refs == req.refs
    assert req.body == original  # la nominal no se modificó


def test_k_acotado_por_presupuesto_y_K(model):
    op = model.operation("POST /transacciones")
    mut = m5(model, k=5)
    req = mut.nominal(op, registry(**{CUENTA: [1]}))
    assert len(mut.next_variants(op, req, remaining=2)) == 2
    assert len(mut.next_variants(op, req, remaining=0)) == 0
    assert m5(model, k=0).next_variants(op, req, remaining=100) == []


def test_delete_y_sin_parametros_no_generan_variantes(model):
    mut = m5(model)
    reg = registry(**{CLIENTE: [1]})
    op = model.operation("DELETE /clientes/{clienteId}")
    assert mut.next_variants(op, mut.nominal(op, reg), 100) == []
    op = model.operation("GET /salud")
    assert mut.next_variants(op, mut.nominal(op, reg), 100) == []


def test_parametro_de_ruta_nulo():
    doc = {"openapi": "3.0.0", "paths": {"/x/{codigo}": {"get": {
        "parameters": [{"name": "codigo", "in": "path", "required": True, "schema": {"type": "integer"}}],
        "responses": {"200": {"description": "ok"}}}}}}
    model = parse(doc)
    # /x/{codigo} define el tipo "x", así que codigo es una referencia; sin
    # segmento previo no lo sería. Aquí se comprueba solo la sustitución.
    mut = BoundedStateMutator(model.resolver, random.Random(0))
    from wdfs.mutator import Param
    from wdfs.http import Request
    v = mut.apply(Request("k", "GET", "/x/{codigo}", path_params={"codigo": 5}),
                  Param("path", "codigo", {}), None)
    assert v.path() == "/x/null"


def test_sin_opcionales_si_se_desactiva(model):
    mut = m5(model)
    mut.gen.include_optional = False
    req = mut.nominal(model.operation("POST /transacciones"), registry(**{CUENTA: [1]}))
    assert "referenciaId" not in req.body


def test_formatos(model):
    from wdfs.mutator import ValueGenerator
    import random as _r
    g = ValueGenerator(model.resolver, _r.Random(3))
    import datetime, re, uuid
    datetime.date.fromisoformat(g.generate({"type": "string", "format": "date"}))
    assert re.fullmatch(r"[a-z]+@ejemplo\.test", g.generate({"type": "string", "format": "email"}))
    uuid.UUID(g.generate({"type": "string", "format": "uuid"}))
    assert g.generate({"type": "string", "format": "uri"}).startswith("http://")
