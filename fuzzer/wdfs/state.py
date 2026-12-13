"""M3 ``RuntimeStateStore``: registro Σ, proyección π y rehidratación.

Implementa la Definición de registro, la función act(Σ, r, ρ), la Definición de
proyección de estado y el Algoritmo de rehidratación de un prefijo (capítulo de
la propuesta).

Como M5 todavía no existe, la construcción y el envío de la solicitud nominal
se inyectan como una función ``send_nominal(r, registro, profundidad)`` que
devuelve ``(req, ρ)`` y lanza :class:`BudgetExhausted` si no queda presupuesto.
"""

from __future__ import annotations

from typing import Any, Callable, Sequence

from .http import Request, Response
from .oas_parser import ID_PATH_PREFIX, ID_WHOLE_BODY, Operation
from .oracle import BudgetExhausted

EXITO, FALLO, AGOTADO = "exito", "fallo", "agotado"


class _Bottom:
    """Centinela ⊥: su proyección es distinta de la de toda secuencia."""

    def __repr__(self) -> str:
        return "⊥"


BOTTOM = _Bottom()


def projection(S: Sequence[Operation]) -> tuple[str, ...]:
    """π(S): subsecuencia de operaciones no seguras, en el mismo orden."""
    return tuple(op.key for op in S if not op.is_safe)


def same_projection(S: Sequence[Operation], S_act: Sequence[Operation] | _Bottom) -> bool:
    if S_act is BOTTOM:
        return False
    return projection(S) == projection(S_act)  # type: ignore[arg-type]


def produced_id(source: str, req: Request, resp: Response) -> Any:
    """Identificador producido según su fuente (ver ``Operation.produces``).

    Devuelve ``None`` si la respuesta no lo trae.
    """
    if source == ID_WHOLE_BODY:  # regla 3a
        b = resp.body
        if isinstance(b, (int, str)) and not isinstance(b, bool):
            return b
        return None
    if source.startswith(ID_PATH_PREFIX):  # regla 3b
        return req.path_params.get(source[len(ID_PATH_PREFIX):])
    body = resp.body if isinstance(resp.body, dict) else {}
    return body.get(source)


class Registry:
    """Σ : T -> Id*, una lista de identificadores por tipo, en orden de inserción."""

    def __init__(self) -> None:
        self._ids: dict[str, list[Any]] = {}

    def reset(self) -> None:
        """Σ <- Σ_ε."""
        self._ids.clear()

    def ids(self, tau: str) -> list[Any]:
        return list(self._ids.get(tau, []))

    def latest(self, tau: str) -> Any:
        """Último identificador de Σ(τ), el que usa una solicitud nominal."""
        lst = self._ids.get(tau)
        if not lst:
            raise KeyError(tau)
        return lst[-1]

    def context(self) -> frozenset[str]:
        """c(Σ): tipos con al menos un identificador."""
        return frozenset(t for t, lst in self._ids.items() if lst)

    def admissible(self, op: Operation) -> bool:
        """A(r, S) = 1 si y solo si C(r) ⊆ c(Σ_S)."""
        return op.C <= self.context()

    def apply(self, op: Operation, req: Request, resp: Response) -> list[str]:
        """Σ <- act(Σ, r, ρ). No hace nada si ρ no es 2xx.

        Devuelve los tipos de P(r) cuya respuesta no trajo identificador; el
        llamador puede anotarlo, porque ese caso hace que una sucesora deje de
        ser admisible.
        """
        if not resp.ok:
            return []
        # Paso 1: quitar el identificador usado de cada tipo eliminado.
        for tau in op.X:
            used = req.refs.get(tau)
            lst = self._ids.get(tau, [])
            for i in range(len(lst) - 1, -1, -1):
                if lst[i] == used:
                    del lst[i]
                    break
        # Paso 2: añadir al final el identificador producido de cada tipo.
        missing = []
        for tau, source in op.produces.items():
            value = produced_id(source, req, resp)
            if value is None:
                missing.append(tau)
            else:
                self._ids.setdefault(tau, []).append(value)
        return missing

    def snapshot(self) -> dict[str, list[Any]]:
        return {t: list(v) for t, v in self._ids.items() if v}


SendNominal = Callable[[Operation, Registry, int], tuple[Request, Response]]


class RuntimeStateStore:
    """Registro vigente Σ y secuencia materializada S_act."""

    def __init__(self) -> None:
        self.registry = Registry()
        self.S_act: list[Operation] | _Bottom = []

    def needs_rehydration(self, S: Sequence[Operation]) -> bool:
        """Regla 1 del retroceso: rehidratar solo si π(S) ≠ π(S_act)."""
        return not same_projection(S, self.S_act)

    def rehydrate(self, S: Sequence[Operation], send_nominal: SendNominal,
                  exhausted: Callable[[], bool] = lambda: False) -> str:
        """Algoritmo de rehidratación. Devuelve ``exito``, ``fallo`` o ``agotado``.

        Regla 2 del retroceso: se reenvían solo las operaciones de π(S). Tras un
        fallo, S_act pasa a ser ⊥. Tras un éxito, S_act = S. ``exhausted``
        indica si n >= B; se comprueba antes que la admisibilidad, como en el
        algoritmo.
        """
        reg = self.registry
        reg.reset()
        unsafe = [op for op in S if not op.is_safe]
        for depth, op in enumerate(unsafe, start=1):
            if exhausted():
                self.S_act = BOTTOM
                return AGOTADO
            if not reg.admissible(op):
                self.S_act = BOTTOM
                return FALLO
            try:
                req, resp = send_nominal(op, reg, depth)
            except BudgetExhausted:
                self.S_act = BOTTOM
                return AGOTADO
            if not resp.ok:
                self.S_act = BOTTOM
                return FALLO
            reg.apply(op, req, resp)
        self.S_act = list(S)
        return EXITO
