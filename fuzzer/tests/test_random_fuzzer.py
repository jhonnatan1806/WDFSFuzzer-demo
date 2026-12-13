import random
from pathlib import Path

import pytest

from baselines.random_fuzzer import RandomFuzzer
from fakes import FakeBank
from wdfs.mutator import BoundedStateMutator
from wdfs.naming import type_key
from wdfs.oas_parser import parse
from wdfs.oracle import EXP, MUT, REH, FaultOracleLogger
from wdfs.run import run_campaign
from wdfs.state import Registry

SPEC = Path(__file__).parent / "specs" / "banco_mini.yaml"


@pytest.fixture(scope="module")
def model():
    return parse(SPEC)


def fuzzer(model, bank, B=300, l_max=3, seed=1, k_mut=5):
    oracle = FaultOracleLogger(bank, B)
    mut = BoundedStateMutator(model.resolver, random.Random(seed), k_mut)
    return RandomFuzzer(model, mut, oracle, l_max, random.Random(f"seleccion-{seed}"))


def exp_records(f):
    return [r for r in f.M6.trace if r.kind == EXP]


def test_presupuesto_y_sin_rehidratacion(model):
    for B in (1, 5, 300):
        f = fuzzer(model, FakeBank(), B=B)
        f.run()
        assert f.M6.n == B  # sin pila que se agote: siempre gasta el presupuesto
        assert all(r.kind != REH for r in f.M6.trace)


def test_estructura_de_secuencias(model):
    f = fuzzer(model, FakeBank(), B=400, l_max=3)
    f.run()
    exp = exp_records(f)
    # d empieza en 1, crece de uno en uno y vuelve a 1 solo si la secuencia
    # concluyó: respuesta no 2xx o d = L_max.
    assert exp[0].depth == 1
    for prev, cur in zip(exp, exp[1:]):
        concluded = not (200 <= prev.status < 300) or prev.depth == 3
        assert cur.depth == (1 if concluded else prev.depth + 1)
    assert max(r.depth for r in exp) <= 3


def test_mutacion_solo_tras_2xx(model):
    f = fuzzer(model, FakeBank(), B=400)
    f.run()
    t = f.M6.trace
    for i, rec in enumerate(t):
        if rec.kind == MUT:
            prev = next(p for p in reversed(t[:i]) if p.kind != MUT)
            assert prev.kind == EXP and prev.op == rec.op and 200 <= prev.status < 300


def test_usa_operaciones_no_admisibles(model):
    f = fuzzer(model, FakeBank(), B=400)
    f.run()
    # Con el registro vacío intenta operaciones con referencias (W-DFS no lo hace).
    assert any(r.depth == 1 and "{" in r.op for r in exp_records(f))


def test_referencia_ausente_se_genera(model):
    mut = BoundedStateMutator(model.resolver, random.Random(0))
    op = model.operation("POST /transacciones")
    with pytest.raises(KeyError):
        mut.nominal(op, Registry())
    req = mut.nominal(op, Registry(), allow_missing=True)
    assert isinstance(req.body["cuenta_id"], int) and req.refs == {}
    reg = Registry()
    reg._ids[type_key("cuenta")] = [77]
    assert mut.nominal(op, reg, allow_missing=True).body["cuenta_id"] == 77


def test_determinista(model):
    runs = []
    for _ in range(2):
        f = fuzzer(model, FakeBank(), B=200, seed=5)
        f.run()
        runs.append([(r.kind, r.op, r.depth, r.status, r.origin) for r in f.M6.trace])
    assert runs[0] == runs[1]


def test_lanzador(tmp_path):
    cfg = {"spec": SPEC, "strategy": "random", "B": 50, "L_max": 3, "K_mut": 5}
    o = run_campaign(cfg, seed=2, transport=FakeBank(), out=tmp_path / "r")
    assert o.n == 50 and (tmp_path / "r" / "traza.jsonl").exists()
