from pathlib import Path

import pytest

from wdfs.graph import build
from wdfs.naming import type_key
from wdfs.oas_parser import parse

SPEC = Path(__file__).parent / "specs" / "banco_mini.yaml"


@pytest.fixture(scope="module")
def graph():
    return build(parse(SPEC))


def test_aristas(graph):
    assert set(graph.edges) == {
        ("POST /clientes", "GET /clientes/{clienteId}"),
        ("POST /clientes", "PUT /clientes/{clienteId}"),
        ("POST /clientes", "DELETE /clientes/{clienteId}"),
        ("POST /clientes", "POST /clientes/{clienteId}/cuentas"),
        ("POST /clientes/{clienteId}/cuentas", "GET /cuentas/{cuentaId}"),
        ("POST /clientes/{clienteId}/cuentas", "POST /transacciones"),
        ("POST /transacciones", "GET /transacciones/{transaccionId}"),
        ("POST /categorias", "POST /categorias"),
    }


def test_definicion_de_aristas(graph):
    # E = {(u, v) : P(u) ∩ C(v) ≠ ∅} y D(u, v) = P(u) ∩ C(v).
    for u in graph.nodes:
        for v in graph.nodes:
            d = u.P & v.C
            assert graph.D(u, v) == d
            assert ((u.key, v.key) in graph.edges) == bool(d)


def test_D(graph):
    assert graph.D("POST /transacciones", "GET /transacciones/{transaccionId}") == {type_key("transaccion")}


def test_grados(graph):
    assert graph.out_degree("POST /clientes") == 4
    assert graph.out_degree("GET /salud") == 0
    assert graph.delta_max == 4


def test_sucesores_en_orden_de_V(graph):
    assert graph.successors["POST /clientes"] == [
        "GET /clientes/{clienteId}",
        "PUT /clientes/{clienteId}",
        "DELETE /clientes/{clienteId}",
        "POST /clientes/{clienteId}/cuentas",
    ]


def test_puntos_de_entrada(graph):
    assert [op.key for op in graph.entry_points()] == ["GET /salud", "GET /clientes", "POST /clientes"]


def test_api_sin_operaciones():
    g = build(parse({"openapi": "3.0.0", "paths": {}}))
    assert g.delta_max == 0 and not g.edges
