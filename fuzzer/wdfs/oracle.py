"""M6 ``FaultOracleLogger``: envío con presupuesto, contadores, traza y fallos.

Toda solicitud de la campaña pasa por :meth:`FaultOracleLogger.send`, que

* no envía nada si ya se alcanzó el presupuesto (``n >= B``) y en ese caso lanza
  :class:`BudgetExhausted`;
* incrementa ``n`` y anota el registro ``e_i = (κ_i, r_i, d_i, h_i, t_i)`` de la
  Definición de traza (capítulo de metodología experimental);
* registra como fallo toda respuesta HTTP 500, con la firma ``(r, o)`` de la
  Definición de firma de fallo (capítulo de la propuesta).

También guarda los contadores a_{r,c}, s_{r,c} y n_r que usan los términos F y
N de la prioridad. Solo los actualiza :meth:`count_exploration`, que el
explorador llama tras una solicitud nominal de exploración; las de mutación y
de rehidratación no los modifican.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .http import Request, Response, TransportFn

EXP, MUT, REH = "exp", "mut", "reh"
KINDS = (EXP, MUT, REH)
NOMINAL = "nominal"


class BudgetExhausted(Exception):
    """Se intentó enviar una solicitud con n >= B."""


Context = frozenset  # c(Σ): conjunto de tipos con al menos un identificador


@dataclass
class TraceRecord:
    i: int  # posición en la traza, desde 1
    kind: str  # κ_i
    op: str  # r_i
    depth: int  # d_i
    status: int  # h_i (0 si hubo error de transporte)
    t: float  # t_i, segundos desde el inicio de la campaña
    origin: Any = NOMINAL  # "nominal" o (parámetro, categoría) para variantes

    def to_dict(self) -> dict[str, Any]:
        o = self.origin if isinstance(self.origin, str) else list(self.origin)
        return {"i": self.i, "kind": self.kind, "op": self.op, "depth": self.depth,
                "status": self.status, "t": round(self.t, 6), "origin": o}


@dataclass
class Fault:
    """Fallo único: la primera respuesta HTTP 500 con una firma dada."""

    signature: tuple[str, Any]
    first_index: int
    first_time: float
    kind: str
    sequence: list[str]
    request: dict[str, Any]
    response_text: str
    occurrences: int = 1

    def to_dict(self) -> dict[str, Any]:
        op, o = self.signature
        return {"op": op, "origin": o if isinstance(o, str) else list(o),
                "first_index": self.first_index, "first_time": round(self.first_time, 6),
                "kind": self.kind, "sequence": self.sequence, "request": self.request,
                "response": self.response_text, "occurrences": self.occurrences}


class FaultOracleLogger:
    def __init__(self, transport: TransportFn, budget: int,
                 clock: Callable[[], float] = time.perf_counter):
        if budget < 1:
            raise ValueError("El presupuesto B debe ser al menos 1")
        self.transport = transport
        self.B = budget
        self.clock = clock
        self.t0 = clock()
        self.n = 0
        self.trace: list[TraceRecord] = []
        self.events: list[dict[str, Any]] = []
        self.faults: dict[tuple[str, Any], Fault] = {}
        self.a: dict[tuple[str, Context], int] = {}
        self.s: dict[tuple[str, Context], int] = {}
        self.n_r: dict[str, int] = {}

    # -- presupuesto -----------------------------------------------------

    @property
    def remaining(self) -> int:
        return self.B - self.n

    @property
    def exhausted(self) -> bool:
        return self.n >= self.B

    # -- envío -----------------------------------------------------------

    def send(self, req: Request, kind: str, depth: int,
             sequence: Iterable[str] = (), origin: Any = NOMINAL) -> Response:
        """Envía ``req`` y la anota. ``sequence`` es la secuencia materializada
        a la que pertenece (se guarda solo si la respuesta es HTTP 500)."""
        if kind not in KINDS:
            raise ValueError(f"Tipo de solicitud desconocido: {kind}")
        if self.n >= self.B:
            raise BudgetExhausted()
        self.n += 1
        resp = self.transport(req)
        t = self.clock() - self.t0
        if not isinstance(origin, str):
            origin = tuple(origin)
        self.trace.append(TraceRecord(self.n, kind, req.op_key, depth, resp.status, t, origin))
        if resp.status == 500:
            self._record_fault(req, resp, kind, t, list(sequence), origin)
        return resp

    def _record_fault(self, req: Request, resp: Response, kind: str, t: float,
                      sequence: list[str], origin: Any) -> None:
        sig = (req.op_key, origin)  # el origen de exploración y rehidratación es "nominal"
        if sig in self.faults:
            self.faults[sig].occurrences += 1
        else:
            self.faults[sig] = Fault(sig, self.n, t, kind, sequence, req.to_dict(), resp.text)

    def log_event(self, name: str, **data: Any) -> None:
        """Eventos que no son solicitudes, p. ej. una rehidratación fallida."""
        self.events.append({"event": name, "after": self.n, **data})

    # -- contadores de F y N --------------------------------------------

    def count_exploration(self, op_key: str, context: Context, ok: bool) -> None:
        k = (op_key, frozenset(context))
        self.a[k] = self.a.get(k, 0) + 1
        if ok:
            self.s[k] = self.s.get(k, 0) + 1
        self.n_r[op_key] = self.n_r.get(op_key, 0) + 1

    def attempts(self, op_key: str, context: Context) -> tuple[int, int]:
        """(s_{r,c}, a_{r,c})."""
        k = (op_key, frozenset(context))
        return self.s.get(k, 0), self.a.get(k, 0)

    def visits(self, op_key: str) -> int:
        """n_r."""
        return self.n_r.get(op_key, 0)

    # -- salida ----------------------------------------------------------

    def write(self, directory: str | Path, metadata: dict[str, Any] | None = None) -> Path:
        """Escribe ``traza.jsonl``, ``fallos.json``, ``eventos.json`` y ``campania.json``."""
        out = Path(directory)
        out.mkdir(parents=True, exist_ok=True)
        with open(out / "traza.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for rec in self.trace:
                f.write(json.dumps(rec.to_dict(), ensure_ascii=False) + "\n")
        dump = lambda name, obj: (out / name).write_text(
            json.dumps(obj, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        dump("fallos.json", [f.to_dict() for f in self.faults.values()])
        dump("eventos.json", self.events)
        dump("campania.json", {**(metadata or {}), "B": self.B, "n": self.n,
                               "fallos_unicos": len(self.faults)})
        return out
