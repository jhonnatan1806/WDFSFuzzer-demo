import json
from itertools import count

import pytest

from wdfs.http import Request, Response
from wdfs.oracle import EXP, MUT, REH, BudgetExhausted, FaultOracleLogger


def fixed(status):
    return lambda req: Response(status, None, f"status {status}")


def fake_clock():
    c = count()
    return lambda: float(next(c))


def req(key="POST /a"):
    return Request(key, key.split()[0], key.split()[1])


def test_presupuesto_nunca_se_supera():
    o = FaultOracleLogger(fixed(200), budget=3)
    for _ in range(3):
        o.send(req(), EXP, 1)
    assert o.exhausted and o.remaining == 0
    with pytest.raises(BudgetExhausted):
        o.send(req(), EXP, 1)
    assert o.n == 3 and len(o.trace) == 3


def test_presupuesto_invalido():
    with pytest.raises(ValueError):
        FaultOracleLogger(fixed(200), budget=0)


def test_registro_de_traza():
    o = FaultOracleLogger(fixed(201), budget=10, clock=fake_clock())
    o.send(req("POST /clientes"), EXP, 1)
    o.send(req("POST /clientes"), MUT, 1, origin=("nombre", "nulo"))
    r = o.trace[1]
    assert (r.i, r.kind, r.op, r.depth, r.status) == (2, MUT, "POST /clientes", 1, 201)
    assert r.t == 2.0  # el reloj vale 0 al crear la campaña
    assert r.origin == ("nombre", "nulo")


def test_firma_de_fallo_y_ocurrencias():
    o = FaultOracleLogger(fixed(500), budget=10)
    o.send(req("POST /a"), EXP, 1, sequence=["POST /a"])
    o.send(req("POST /a"), REH, 1)  # rehidratación: también es origen nominal
    o.send(req("POST /a"), MUT, 1, origin=("monto", "fuera_de_limite"))
    o.send(req("POST /a"), MUT, 1, origin=["monto", "fuera_de_limite"])
    o.send(req("POST /b"), EXP, 2)
    assert set(o.faults) == {
        ("POST /a", "nominal"),
        ("POST /a", ("monto", "fuera_de_limite")),
        ("POST /b", "nominal"),
    }
    f = o.faults[("POST /a", "nominal")]
    assert f.occurrences == 2 and f.first_index == 1 and f.sequence == ["POST /a"]
    assert o.faults[("POST /a", ("monto", "fuera_de_limite"))].occurrences == 2


def test_solo_500_es_fallo():
    for status in (0, 400, 404, 501, 503):
        o = FaultOracleLogger(fixed(status), budget=1)
        o.send(req(), EXP, 1)
        assert not o.faults


def test_contadores_F_y_N():
    o = FaultOracleLogger(fixed(200), budget=10)
    c1, c2 = frozenset(), frozenset({"cliente"})
    o.count_exploration("GET /x", c1, ok=True)
    o.count_exploration("GET /x", c1, ok=False)
    o.count_exploration("GET /x", c2, ok=True)
    assert o.attempts("GET /x", c1) == (1, 2)
    assert o.attempts("GET /x", c2) == (1, 1)
    assert o.attempts("GET /y", c1) == (0, 0)
    assert o.visits("GET /x") == 3 and o.visits("GET /y") == 0


def test_send_no_toca_contadores():
    o = FaultOracleLogger(fixed(200), budget=10)
    o.send(req(), EXP, 1)
    assert o.visits("POST /a") == 0


def test_escritura(tmp_path):
    o = FaultOracleLogger(fixed(500), budget=2, clock=fake_clock())
    o.send(req(), EXP, 1)
    o.log_event("rehidratacion_fallida", prefijo=["POST /a"])
    out = o.write(tmp_path / "c1", {"estrategia": "wdfs", "semilla": 7})
    lines = (out / "traza.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0]) == {"i": 1, "kind": "exp", "op": "POST /a", "depth": 1,
                                    "status": 500, "t": 1.0, "origin": "nominal"}
    assert json.loads((out / "fallos.json").read_text(encoding="utf-8"))[0]["op"] == "POST /a"
    assert json.loads((out / "eventos.json").read_text(encoding="utf-8"))[0]["after"] == 1
    meta = json.loads((out / "campania.json").read_text(encoding="utf-8"))
    assert meta == {"estrategia": "wdfs", "semilla": 7, "B": 2, "n": 1, "fallos_unicos": 1}
