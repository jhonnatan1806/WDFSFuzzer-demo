from pathlib import Path

import pytest

from fakes import FakeBank, nominal_request
from wdfs.http import Request, Response
from wdfs.naming import type_key
from wdfs.oas_parser import parse
from wdfs.oracle import EXP, REH, FaultOracleLogger
from wdfs.state import AGOTADO, BOTTOM, EXITO, FALLO, Registry, RuntimeStateStore, projection

SPEC = Path(__file__).parent / "specs" / "banco_mini.yaml"
CLIENTE, CUENTA = type_key("cliente"), type_key("cuenta")


@pytest.fixture(scope="module")
def model():
    return parse(SPEC)


def op(model, key):
    return model.operation(key)


def sender(oracle):
    def send(o, reg, depth):
        r = nominal_request(o, reg)
        return r, oracle.send(r, REH, depth)
    return send


# -- Registro y act ---------------------------------------------------------


def test_registro_vacio(model):
    reg = Registry()
    assert reg.context() == frozenset()
    assert reg.admissible(op(model, "POST /clientes"))
    assert not reg.admissible(op(model, "GET /clientes/{clienteId}"))


def test_act_produce_y_elimina(model):
    reg = Registry()
    post = op(model, "POST /clientes")
    reg.apply(post, Request(post.key, "POST", "/clientes"), Response(201, {"id": 7}))
    reg.apply(post, Request(post.key, "POST", "/clientes"), Response(201, {"id": 8}))
    assert reg.ids(CLIENTE) == [7, 8] and reg.latest(CLIENTE) == 8
    assert reg.context() == {CLIENTE}

    dele = op(model, "DELETE /clientes/{clienteId}")
    reg.apply(dele, Request(dele.key, "DELETE", dele.path, refs={CLIENTE: 8}), Response(204))
    assert reg.ids(CLIENTE) == [7]
    reg.apply(dele, Request(dele.key, "DELETE", dele.path, refs={CLIENTE: 7}), Response(204))
    assert reg.context() == frozenset()


def test_act_sin_2xx_no_cambia(model):
    reg = Registry()
    post = op(model, "POST /clientes")
    reg.apply(post, Request(post.key, "POST", "/clientes"), Response(500, {"id": 1}))
    assert reg.context() == frozenset()


def test_act_respuesta_sin_identificador(model):
    reg = Registry()
    post = op(model, "POST /clientes")
    missing = reg.apply(post, Request(post.key, "POST", "/clientes"), Response(201, {"nombre": "x"}))
    assert missing == [CLIENTE] and reg.context() == frozenset()


# -- Proyección -------------------------------------------------------------


def test_proyeccion(model):
    S = [op(model, "POST /clientes"), op(model, "GET /clientes/{clienteId}"),
         op(model, "POST /clientes/{clienteId}/cuentas"), op(model, "GET /cuentas/{cuentaId}")]
    assert projection(S) == ("POST /clientes", "POST /clientes/{clienteId}/cuentas")
    assert projection([]) == ()


def test_regla_de_rehidratacion(model):
    store = RuntimeStateStore()
    post, get = op(model, "POST /clientes"), op(model, "GET /clientes/{clienteId}")
    store.S_act = [post, get]
    assert not store.needs_rehydration([post])  # tras un GET no se rehidrata
    assert store.needs_rehydration([])
    store.S_act = BOTTOM
    assert store.needs_rehydration([])  # ⊥ obliga a rehidratar


# -- Rehidratación -----------------------------------------------------------


def test_rehidratacion_exitosa_solo_reenvia_no_seguras(model):
    bank = FakeBank()
    oracle = FaultOracleLogger(bank, budget=50)
    store = RuntimeStateStore()
    S = [op(model, "POST /clientes"), op(model, "GET /clientes/{clienteId}"),
         op(model, "POST /clientes/{clienteId}/cuentas")]
    assert store.rehydrate(S, sender(oracle), lambda: oracle.exhausted) == EXITO
    assert [r.op_key for r in bank.received] == ["POST /clientes", "POST /clientes/{clienteId}/cuentas"]
    assert [rec.kind for rec in oracle.trace] == [REH, REH]
    assert [rec.depth for rec in oracle.trace] == [1, 2]
    assert store.registry.context() == {CLIENTE, CUENTA}
    assert store.S_act == S
    # Identificadores nuevos en cada materialización.
    first = store.registry.latest(CUENTA)
    store.rehydrate(S, sender(oracle), lambda: oracle.exhausted)
    assert store.registry.latest(CUENTA) != first
    assert store.registry.ids(CUENTA) == [store.registry.latest(CUENTA)]  # reinicia a Σ_ε


def test_rehidratacion_falla_si_rechazada(model):
    bank = FakeBank(reject={"POST /clientes/{clienteId}/cuentas"})
    oracle = FaultOracleLogger(bank, budget=50)
    store = RuntimeStateStore()
    S = [op(model, "POST /clientes"), op(model, "POST /clientes/{clienteId}/cuentas")]
    assert store.rehydrate(S, sender(oracle), lambda: oracle.exhausted) == FALLO
    assert store.S_act is BOTTOM


def test_rehidratacion_falla_si_falta_identificador(model):
    bank = FakeBank()
    oracle = FaultOracleLogger(bank, budget=50)
    store = RuntimeStateStore()
    # POST /transacciones necesita una cuenta que el prefijo no crea.
    S = [op(model, "POST /clientes"), op(model, "POST /transacciones")]
    assert store.rehydrate(S, sender(oracle), lambda: oracle.exhausted) == FALLO
    assert len(bank.received) == 1  # no se envía la operación no admisible


def test_rehidratacion_agota_presupuesto(model):
    bank = FakeBank()
    oracle = FaultOracleLogger(bank, budget=1)
    store = RuntimeStateStore()
    S = [op(model, "POST /clientes"), op(model, "POST /clientes/{clienteId}/cuentas")]
    assert store.rehydrate(S, sender(oracle), lambda: oracle.exhausted) == AGOTADO
    assert oracle.n == 1 and store.S_act is BOTTOM


def test_rehidratacion_registra_500(model):
    bank = FakeBank(crash={"POST /clientes"})
    oracle = FaultOracleLogger(bank, budget=5)
    store = RuntimeStateStore()
    assert store.rehydrate([op(model, "POST /clientes")], sender(oracle)) == FALLO
    assert ("POST /clientes", "nominal") in oracle.faults


def test_prefijo_vacio(model):
    store = RuntimeStateStore()
    store.registry._ids[CLIENTE] = [1]
    assert store.rehydrate([], sender(FaultOracleLogger(FakeBank(), 1))) == EXITO
    assert store.registry.context() == frozenset() and store.S_act == []
