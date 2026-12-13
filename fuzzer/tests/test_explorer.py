import json
import random
from pathlib import Path

import pytest

from fakes import FakeBank
from wdfs.explorer import FIXED, WEIGHTED, Coefficients, WeightedDFSExplorer
from wdfs.graph import build
from wdfs.mutator import BoundedStateMutator
from wdfs.naming import type_key
from wdfs.oas_parser import parse
from wdfs.oracle import EXP, MUT, REH, FaultOracleLogger
from wdfs.run import run_campaign

SPEC = Path(__file__).parent / "specs" / "banco_mini.yaml"
COEF = Coefficients(0.4, 0.3, 0.2, 0.1)
CLIENTE = type_key("cliente")


@pytest.fixture(scope="module")
def model():
    return parse(SPEC)


def explorer(model, bank, B=60, l_max=4, ordering=WEIGHTED, seed=1, k_mut=5):
    oracle = FaultOracleLogger(bank, B)
    mut = BoundedStateMutator(model.resolver, random.Random(seed), k_mut)
    coef = COEF if ordering == WEIGHTED else None
    return WeightedDFSExplorer(build(model), mut, oracle, l_max, coef, ordering)


def exp_ops(oracle):
    return [r.op for r in oracle.trace if r.kind == EXP]


def test_coeficientes_invalidos():
    with pytest.raises(ValueError):
        Coefficients(0.5, 0.5, 0.5, -0.5)
    with pytest.raises(ValueError):
        Coefficients(0.5, 0.2, 0.2, 0.2)


def test_terminos_de_W(model):
    ex = explorer(model, FakeBank())
    post = model.operation("POST /clientes")
    assert ex.H(post, frozenset()) == 1.0  # 4 sucesoras pendientes, Δmax = 4
    assert ex.H(post, frozenset({CLIENTE})) == 0.0
    assert ex.F(post, frozenset()) == 0.5 and ex.N(post) == 1.0
    assert ex.R(model.operation("DELETE /clientes/{clienteId}")) == 1.0
    assert ex.W(post, frozenset()) == pytest.approx(0.4 + 0.15 + 0.2)


def test_wdfs_empieza_por_la_productora(model):
    ex = explorer(model, FakeBank())
    ex.run()
    assert exp_ops(ex.M6)[0] == "POST /clientes"


def test_dfs_fija_usa_orden_lexicografico(model):
    ex = explorer(model, FakeBank(), ordering=FIXED)
    ex.run()
    assert exp_ops(ex.M6)[0] == "GET /clientes"  # "/clientes" ≺ "/salud" y GET ≺ POST


def test_presupuesto_respetado(model):
    for B in (1, 2, 7, 60):
        ex = explorer(model, FakeBank(), B=B)
        ex.run()
        assert ex.M6.n <= B and len(ex.M6.trace) == ex.M6.n


def test_terminacion_y_cota_de_iteraciones(model):
    B = 100000
    ex = explorer(model, FakeBank(), B=B, l_max=3, k_mut=0)
    ex.run()
    assert not ex.stack and ex.M6.n < B
    assert ex.iterations <= len(model.operations) * (B + 1)


def test_mutacion_solo_tras_2xx_y_nunca_en_delete(model):
    ex = explorer(model, FakeBank(), B=300)
    ex.run()
    t = ex.M6.trace
    for i, rec in enumerate(t):
        if rec.kind == MUT:
            prev = next(p for p in reversed(t[:i]) if p.kind != MUT)
            assert prev.kind == EXP and prev.op == rec.op and 200 <= prev.status < 300
            assert not rec.op.startswith("DELETE")


def test_profundidad_y_rehidratacion(model):
    ex = explorer(model, FakeBank(), B=300, l_max=4)
    ex.run()
    t = ex.M6.trace
    assert max(r.depth for r in t if r.kind == EXP) <= 4
    assert any(r.kind == REH for r in t)
    # Ninguna solicitud de rehidratación es de una operación segura.
    assert all(not r.op.startswith("GET") for r in t if r.kind == REH)


def test_detecta_500_en_profundidad(model):
    bank = FakeBank(crash={"POST /transacciones"})
    ex = explorer(model, bank, B=200)
    ex.run()
    f = ex.M6.faults[("POST /transacciones", "nominal")]
    assert f.sequence == ["POST /clientes", "POST /clientes/{clienteId}/cuentas", "POST /transacciones"]
    assert f.kind == EXP


def test_determinista_con_la_misma_semilla(model):
    runs = []
    for _ in range(2):
        ex = explorer(model, FakeBank(), B=150, seed=3)
        ex.run()
        runs.append([(r.kind, r.op, r.depth, r.status, r.origin) for r in ex.M6.trace])
    assert runs[0] == runs[1]


def test_rehidratacion_fallida_descarta_marcos(model):
    # Toda segunda creación de cuenta es rechazada: la rehidratación falla.
    class Flaky(FakeBank):
        def __call__(self, req):
            if req.op_key == "POST /clientes/{clienteId}/cuentas" and self.cuentas:
                return self.reject_resp(req)
            return super().__call__(req)

        def reject_resp(self, req):
            self.received.append(req)
            from wdfs.http import Response
            return Response(409)

    ex = explorer(model, Flaky(), B=300)
    ex.run()
    assert any(e["event"] == "rehidratacion_fallida" for e in ex.M6.events)


def test_api_sin_puntos_de_entrada():
    doc = {"openapi": "3.0.0", "paths": {
        "/a": {"post": {"requestBody": {"content": {"application/json": {"schema": {
            "type": "object", "required": ["aId"], "properties": {"aId": {"type": "integer"}}}}}},
            "responses": {"201": {"description": "x", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"id": {"type": "integer"}}}}}}}}}}}
    model = parse(doc)
    ex = explorer(model, FakeBank())
    ex.run()
    assert ex.M6.n == 0 and ex.M6.events[0]["event"] == "sin_puntos_de_entrada"


def test_run_campaign_escribe_salida(tmp_path):
    cfg = {"spec": SPEC, "strategy": "wdfs", "B": 40, "L_max": 3, "K_mut": 5,
           "alpha": 0.4, "beta": 0.3, "gamma": 0.2, "delta": 0.1}
    oracle = run_campaign(cfg, seed=1, transport=FakeBank(crash={"GET /cuentas/{cuentaId}"}),
                          out=tmp_path / "c")
    meta = json.loads((tmp_path / "c" / "campania.json").read_text(encoding="utf-8"))
    assert meta["n"] == oracle.n <= 40 and meta["semilla"] == 1 and meta["V"] == 11
    assert (tmp_path / "c" / "traza.jsonl").exists()


def test_500_en_rehidratacion_guarda_el_prefijo(model):
    class CrashOnSecond(FakeBank):
        def __call__(self, req):
            if req.op_key == "POST /clientes" and self.clientes:
                from wdfs.http import Response
                self.received.append(req)
                return Response(500)
            return super().__call__(req)

    ex = explorer(model, CrashOnSecond(), B=300)
    ex.run()
    reh = [f for f in ex.M6.faults.values() if f.kind == REH]
    exp = [f for f in ex.M6.faults.values() if f.kind == EXP]
    # La primera aparición puede ser de exploración o de rehidratación; si es de
    # rehidratación, la secuencia es el tramo reenviado.
    for f in reh:
        assert f.sequence == ["POST /clientes"]
    assert reh or exp


# -- Orden de desempate ≺_s (decisión del 2026-11-14) ------------------------


def explorer_s(model, bank, ordering, order_seed, B=60):
    oracle = FaultOracleLogger(bank, B)
    mut = BoundedStateMutator(model.resolver, random.Random(1), 5)
    coef = COEF if ordering == WEIGHTED else None
    return WeightedDFSExplorer(build(model), mut, oracle, 4, coef, ordering,
                               random.Random(f"orden-{order_seed}"))


def test_orden_por_semilla_es_una_permutacion_de_V(model):
    ex = explorer_s(model, FakeBank(), FIXED, 1)
    assert sorted(ex.rank.values()) == list(range(len(model.operations)))
    assert set(ex.rank) == {op.key for op in model.operations}


def test_misma_semilla_mismo_orden(model):
    a = explorer_s(model, FakeBank(), FIXED, 7)
    b = explorer_s(model, FakeBank(), FIXED, 7)
    assert a.rank == b.rank
    a.run(); b.run()
    assert exp_ops(a.M6) == exp_ops(b.M6)


def test_dfs_cambia_de_orden_con_la_semilla(model):
    ranks = {tuple(sorted(explorer_s(model, FakeBank(), FIXED, s).rank.items(), key=lambda kv: kv[1]))
             for s in range(1, 6)}
    assert len(ranks) > 1


def test_wdfs_solo_usa_el_orden_para_desempatar(model):
    # Con el registro vacío, POST /clientes tiene la mayor W (H = 1) y debe ir
    # primero con cualquier orden de desempate.
    for s in range(1, 6):
        ex = explorer_s(model, FakeBank(), WEIGHTED, s)
        ex.run()
        assert exp_ops(ex.M6)[0] == "POST /clientes"


def test_wdfs_desempate_sigue_el_rango(model):
    ex = explorer_s(model, FakeBank(), WEIGHTED, 3)
    ctx = frozenset()
    cands = ex.candidates(ex.M3.registry)
    for u, v in zip(cands, cands[1:]):
        wu, wv = round(ex.W(u, ctx), 12), round(ex.W(v, ctx), 12)
        assert wu > wv or (wu == wv and ex.rank[u.key] < ex.rank[v.key])
