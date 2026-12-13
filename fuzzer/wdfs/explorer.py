"""M4 ``WeightedDFSExplorer``: Algoritmo de exploración W-DFS con presupuesto.

Implementa la función de prioridad W(r, S) = αH + βF + γN − δR, la Definición
de preferencia (W descendente y desempate por un orden total de V) y el ciclo
principal del Algoritmo 1 del capítulo de la propuesta.

El orden de desempate es ≺_s, una permutación de V fijada al inicio de la
campaña con un generador derivado de la semilla. Sin generador se usa el
orden lexicográfico ≺ de ruta y método, que es el comportamiento anterior y
el que usan las pruebas.

Con ``ordering="fixed"`` la función Expandir usa solo el orden de desempate,
sin W: es la DFS no ponderada que se usa como estrategia de comparación y
comparte con W-DFS la admisibilidad, la rehidratación, la mutación y el conteo
del presupuesto.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Sequence

from .graph import DependencyGraph
from .oas_parser import Operation
from .oracle import EXP, MUT, REH, BudgetExhausted, FaultOracleLogger
from .mutator import BoundedStateMutator
from .state import AGOTADO, EXITO, FALLO, Registry, RuntimeStateStore

WEIGHTED, FIXED = "weighted", "fixed"


@dataclass(frozen=True)
class Coefficients:
    alpha: float
    beta: float
    gamma: float
    delta: float

    def __post_init__(self) -> None:
        vals = (self.alpha, self.beta, self.gamma, self.delta)
        if any(v < 0 for v in vals):
            raise ValueError("Los coeficientes deben ser no negativos")
        if abs(sum(vals) - 1.0) > 1e-9:
            raise ValueError("Los coeficientes deben sumar 1")


def precedes_key(op: Operation) -> tuple[str, str]:
    """Clave del orden ≺: primero la plantilla de ruta, después el método."""
    return (op.path, op.method)


Frame = tuple[tuple[Operation, ...], Operation]  # (S, r)


class WeightedDFSExplorer:
    def __init__(
        self,
        graph: DependencyGraph,
        mutator: BoundedStateMutator,
        oracle: FaultOracleLogger,
        l_max: int,
        coefficients: Coefficients | None = None,
        ordering: str = WEIGHTED,
        order_rng: random.Random | None = None,
    ):
        if l_max < 1:
            raise ValueError("L_max debe ser al menos 1")
        if ordering not in (WEIGHTED, FIXED):
            raise ValueError(f"Orden desconocido: {ordering}")
        if ordering == WEIGHTED and coefficients is None:
            raise ValueError("W-DFS necesita coeficientes")
        self.G = graph
        self.M5 = mutator
        self.M6 = oracle
        self.M3 = RuntimeStateStore()
        self.l_max = l_max
        self.coef = coefficients
        self.ordering = ordering
        self.stack: list[Frame] = []
        self.iterations = 0
        # Rango de cada operación en el orden de desempate (≺ o ≺_s).
        base = sorted(graph.nodes, key=precedes_key)
        if order_rng is not None:
            order_rng.shuffle(base)
        self.rank = {op.key: i for i, op in enumerate(base)}

    # -- prioridad ---------------------------------------------------------

    def H(self, r: Operation, ctx: frozenset[str]) -> float:
        dmax = self.G.delta_max
        if dmax == 0:
            return 0.0
        pending = sum(1 for v in self.G.successors[r.key] if not self.G.D(r.key, v) <= ctx)
        return pending / dmax

    def F(self, r: Operation, ctx: frozenset[str]) -> float:
        s, a = self.M6.attempts(r.key, ctx)
        return (s + 1) / (a + 2)

    def N(self, r: Operation) -> float:
        return 1.0 / (1 + self.M6.visits(r.key))

    @staticmethod
    def R(r: Operation) -> float:
        return 1.0 if r.method == "DELETE" else 0.0

    def W(self, r: Operation, ctx: frozenset[str]) -> float:
        c = self.coef
        assert c is not None
        return c.alpha * self.H(r, ctx) + c.beta * self.F(r, ctx) + c.gamma * self.N(r) - c.delta * self.R(r)

    def candidates(self, reg: Registry) -> list[Operation]:
        """C_adm(S) ordenado de la más preferida a la menos preferida."""
        ctx = reg.context()
        adm = [op for op in self.G.nodes if op.C <= ctx]
        rank = self.rank
        if self.ordering == FIXED:
            return sorted(adm, key=lambda op: rank[op.key])
        # W se evalúa una vez por candidata, con los contadores vigentes. Se
        # redondea para que dos prioridades iguales no difieran por el error
        # de redondeo de la suma en coma flotante.
        return sorted(adm, key=lambda op: (-round(self.W(op, ctx), 12), rank[op.key]))

    def expand(self, S: tuple[Operation, ...]) -> None:
        """Expandir(S), con Σ = Σ_S: apila de la menos a la más preferida."""
        for r in reversed(self.candidates(self.M3.registry)):
            self.stack.append((S, r))

    # -- envío ------------------------------------------------------------

    def _reh_sender(self, S: tuple[Operation, ...]):
        """Envío nominal de rehidratación; la secuencia anotada es el tramo de
        π(S) reenviado hasta esa solicitud."""
        unsafe = [op.key for op in S if not op.is_safe]

        def send(r: Operation, reg: Registry, depth: int):
            req = self.M5.nominal(r, reg)
            return req, self.M6.send(req, REH, depth, sequence=unsafe[:depth])

        return send

    def _drop_prefix(self, S: tuple[Operation, ...]) -> int:
        """Quita de la pila los marcos cuyo prefijo empieza por S."""
        keys = tuple(op.key for op in S)
        before = len(self.stack)
        self.stack = [f for f in self.stack
                      if tuple(op.key for op in f[0][: len(keys)]) != keys]
        return before - len(self.stack)

    # -- Algoritmo 1 ------------------------------------------------------

    def run(self) -> None:
        M3, M6 = self.M3, self.M6
        reg = M3.registry
        reg.reset()
        M3.S_act = []
        self.stack = []
        self.expand(())
        if not self.stack:
            M6.log_event("sin_puntos_de_entrada")
            return
        while self.stack and not M6.exhausted:
            self.iterations += 1
            S, r = self.stack.pop()
            if M3.needs_rehydration(S):
                e = M3.rehydrate(S, self._reh_sender(S), lambda: M6.exhausted)
                if e == AGOTADO:
                    break
                if e == FALLO:
                    dropped = self._drop_prefix(S)
                    M6.log_event("rehidratacion_fallida", prefijo=[op.key for op in S],
                                 marcos_descartados=dropped + 1)
                    continue
                assert e == EXITO
            if M6.exhausted:
                break
            if not reg.admissible(r):
                M6.log_event("marco_no_admisible", prefijo=[op.key for op in S], op=r.key)
                continue
            ctx = reg.context()
            S2 = S + (r,)
            seq = [op.key for op in S2]
            req = self.M5.nominal(r, reg)
            try:
                resp = M6.send(req, EXP, len(S2), sequence=seq)
            except BudgetExhausted:  # no ocurre: se comprobó arriba
                break
            M6.count_exploration(r.key, ctx, resp.ok)
            if not resp.ok:
                continue
            missing = reg.apply(r, req, resp)
            if missing:
                M6.log_event("identificador_ausente", op=r.key, tipos=sorted(missing))
            M3.S_act = list(S2)
            if r.method != "DELETE":
                for vreq, var in self.M5.next_variants(r, req, M6.remaining):
                    M6.send(vreq, MUT, len(S2), sequence=seq, origin=var.origin)
            if len(S2) < self.l_max and not M6.exhausted:
                self.expand(S2)
