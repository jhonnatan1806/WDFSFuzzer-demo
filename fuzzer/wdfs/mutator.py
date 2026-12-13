"""M5 ``BoundedStateMutator``: solicitudes nominales y mutación acotada.

Implementa la solicitud nominal (Sección de registro y secuencias) y la mutación
acotada con intercalado y cursor (Sección de mutación acotada, Tabla de
operadores de mutación).

Decisiones de implementación que el texto no fija:

* La solicitud nominal incluye las referencias, los parámetros de ruta, los
  parámetros de *query* y cabecera obligatorios y todas las propiedades del
  cuerpo, obligatorias u opcionales (los
  esquemas generados por herramientas como Springfox no declaran ``required``
  y un cuerpo con solo las obligatorias queda vacío). Los parámetros de *query*
  y cabecera opcionales se omiten.
* Los valores respetan ``enum``, ``const``, ``example``, los límites numéricos y
  de longitud y los formatos ``date``, ``date-time``, ``email``, ``uuid`` y
  ``uri``.
* Los parámetros mutables son, en este orden, los parámetros declarados
  (ruta, *query*, cabecera) que no son referencias y las propiedades de primer
  nivel del cuerpo JSON que no son referencias. Las propiedades anidadas no se
  mutan por separado.
* Cada valor de la tabla es un operador. La categoría "valor fuera de límite"
  de un parámetro numérico aporta 0, -1 y, si existen, ``minimum - 1`` y
  ``maximum + 1``, sin repetidos.
"""

from __future__ import annotations

import copy
import random
import string
from dataclasses import dataclass
from typing import Any

from .http import Request
from .oas_parser import Operation, RefResolver
from .state import Registry

FUERA_DE_LIMITE = "fuera_de_limite"
NULO = "nulo"
TIPO_INCOMPATIBLE = "tipo_incompatible"
VACIO = "vacio"
FUERA_DE_DOMINIO = "fuera_de_dominio"

FUERA_ENUM = "__fuera_de_dominio__"


@dataclass(frozen=True)
class Param:
    """Un parámetro mutable p_j de una operación."""

    location: str  # "path", "query", "header" o "body"
    name: str
    schema: Any


@dataclass(frozen=True)
class Variant:
    param: Param
    category: str
    value: Any

    @property
    def origin(self) -> tuple[str, str]:
        return (self.param.name, self.category)


# ---------------------------------------------------------------------------
# Generación de valores
# ---------------------------------------------------------------------------


class ValueGenerator:
    def __init__(self, resolver: RefResolver, rng: random.Random, max_depth: int = 4,
                 include_optional: bool = True):
        self.resolver = resolver
        self.rng = rng
        self.max_depth = max_depth
        self.include_optional = include_optional

    def _object(self, props: dict[str, Any], required: set[str], depth: int) -> dict[str, Any]:
        return {k: self.generate(props[k], depth + 1) for k in props
                if self.include_optional or k in required}

    def generate(self, schema: Any, depth: int = 0) -> Any:
        s = self.resolver.deref(schema) or {}
        if "enum" in s and s["enum"]:
            return self.rng.choice(s["enum"])
        if "const" in s:
            return s["const"]
        if "example" in s:
            return s["example"]
        if s.get("allOf"):
            props, required = self.resolver.object_properties(s)
            if props or s.get("type") == "object":
                if depth >= self.max_depth:
                    return {}
                return self._object(props, required, depth)
            merged: dict[str, Any] = {}
            for part in s["allOf"]:
                merged.update(self.resolver.deref(part) or {})
            merged.pop("allOf", None)
            return self.generate({**merged, **{k: v for k, v in s.items() if k != "allOf"}}, depth)
        for key in ("oneOf", "anyOf"):
            if s.get(key):
                return self.generate(s[key][0], depth)
        t = s.get("type")
        if isinstance(t, list):
            t = next((x for x in t if x != "null"), None)
        if t is None and "properties" in s:
            t = "object"
        if t == "integer":
            lo, hi = self._bounds(s, 1, 100)
            return self.rng.randint(int(lo), int(hi))
        if t == "number":
            lo, hi = self._bounds(s, 1.0, 100.0)
            return round(self.rng.uniform(lo, hi), 2)
        if t == "boolean":
            return self.rng.choice([True, False])
        if t == "array":
            if depth >= self.max_depth:
                return []
            n = max(1, int(s.get("minItems", 1)))
            return [self.generate(s.get("items", {}), depth + 1) for _ in range(n)]
        if t == "object":
            if depth >= self.max_depth:
                return {}
            props, required = self.resolver.object_properties(s)
            return self._object(props, required, depth)
        return self._string(s)

    @staticmethod
    def _bounds(s: dict[str, Any], lo: float, hi: float) -> tuple[float, float]:
        if "minimum" in s:
            lo = s["minimum"] + (1 if s.get("exclusiveMinimum") is True else 0)
        if isinstance(s.get("exclusiveMinimum"), (int, float)) and not isinstance(s.get("exclusiveMinimum"), bool):
            lo = s["exclusiveMinimum"] + 1
        if "maximum" in s:
            hi = s["maximum"] - (1 if s.get("exclusiveMaximum") is True else 0)
        if isinstance(s.get("exclusiveMaximum"), (int, float)) and not isinstance(s.get("exclusiveMaximum"), bool):
            hi = s["exclusiveMaximum"] - 1
        if hi < lo:
            hi = lo
        return lo, hi

    def _string(self, s: dict[str, Any]) -> str:
        fmt = s.get("format")
        r = self.rng
        if fmt == "date":
            return f"2026-{r.randint(1, 12):02d}-{r.randint(1, 28):02d}"
        if fmt == "date-time":
            return f"2026-{r.randint(1, 12):02d}-{r.randint(1, 28):02d}T10:00:00Z"
        if fmt == "email":
            return "".join(r.choices(string.ascii_lowercase, k=8)) + "@ejemplo.test"
        if fmt == "uri":
            return "http://ejemplo.test/" + "".join(r.choices(string.ascii_lowercase, k=8))
        if fmt == "uuid":
            return "%08x-%04x-4%03x-a%03x-%012x" % (
                r.getrandbits(32), r.getrandbits(16), r.getrandbits(12), r.getrandbits(12), r.getrandbits(48))
        lo = int(s.get("minLength", 1))
        hi = int(s.get("maxLength", max(lo, 1) + 8))
        n = r.randint(max(lo, 1) if hi >= 1 else 0, max(hi, lo))
        return "".join(r.choices(string.ascii_letters, k=n))


# ---------------------------------------------------------------------------
# Operadores de mutación (Tabla de operadores)
# ---------------------------------------------------------------------------


def operators(schema: Any, resolver: RefResolver) -> list[tuple[str, Any]]:
    """Op(p): lista ordenada de (categoría, valor) aplicables según el esquema."""
    s = resolver.deref(schema) or {}
    t = s.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), None)
    ops: list[tuple[str, Any]] = []
    if t in ("integer", "number"):
        values: list[Any] = [0, -1]
        if "minimum" in s:
            values.append(s["minimum"] - 1)
        if "maximum" in s:
            values.append(s["maximum"] + 1)
        seen = []
        for v in values:
            if v not in seen:
                seen.append(v)
        ops += [(FUERA_DE_LIMITE, v) for v in seen]
        ops.append((NULO, None))
        ops.append((TIPO_INCOMPATIBLE, "abc"))
    elif t == "string" or (t is None and "enum" in s):
        ops.append((NULO, None))
        ops.append((TIPO_INCOMPATIBLE, 12345))
        ops.append((VACIO, ""))
        if s.get("enum"):
            ops.append((FUERA_DE_DOMINIO, FUERA_ENUM))
    else:  # boolean, array, object o sin tipo
        ops.append((NULO, None))
        ops.append((TIPO_INCOMPATIBLE, "abc"))
    return ops


def interleave(lists: list[list[Any]]) -> list[Any]:
    """Intercalado round-robin: el primero de cada lista, luego el segundo..."""
    out = []
    for i in range(max((len(x) for x in lists), default=0)):
        for x in lists:
            if i < len(x):
                out.append(x[i])
    return out


# ---------------------------------------------------------------------------
# M5
# ---------------------------------------------------------------------------


class BoundedStateMutator:
    def __init__(self, resolver: RefResolver, rng: random.Random, k_mut: int = 5):
        if k_mut < 0:
            raise ValueError("K_mut debe ser no negativo")
        self.resolver = resolver
        self.gen = ValueGenerator(resolver, rng)
        self.k_mut = k_mut
        self.cursor: dict[str, int] = {}  # q_r
        self._variants: dict[str, list[tuple[Param, str, Any]]] = {}

    # -- parámetros --------------------------------------------------------

    @staticmethod
    def _ref_names(op: Operation) -> set[tuple[str, str]]:
        return {(b.location, b.name) for bs in op.consumes.values() for b in bs}

    def mutable_params(self, op: Operation) -> list[Param]:
        """p_1, ..., p_m en el orden de la especificación."""
        refs = self._ref_names(op)
        params = []
        for p in op.parameters:
            loc = p.get("in")
            if loc in ("path", "query", "header") and (loc, p.get("name")) not in refs:
                params.append(Param(loc, p["name"], p.get("schema", {})))
        if op.request_schema is not None:
            props, _ = self.resolver.object_properties(op.request_schema)
            for name, sch in props.items():
                if ("body", name) not in refs:
                    params.append(Param("body", name, sch))
        return params

    def variant_list(self, op: Operation) -> list[tuple[Param, str, Any]]:
        """Λ_r, con longitud λ_r."""
        if op.key not in self._variants:
            per_param = [[(p, c, v) for c, v in operators(p.schema, self.resolver)]
                         for p in self.mutable_params(op)]
            self._variants[op.key] = interleave(per_param)
        return self._variants[op.key]

    # -- solicitud nominal -------------------------------------------------

    def _binding_schema(self, op: Operation, location: str, name: str) -> Any:
        if location == "path":
            for p in op.parameters:
                if p.get("in") == "path" and p.get("name") == name:
                    return p.get("schema", {})
            return {"type": "integer"}
        props, _ = self.resolver.object_properties(op.request_schema)
        return props.get(name, {"type": "integer"})

    def nominal(self, op: Operation, reg: Registry, allow_missing: bool = False) -> Request:
        """Solicitud nominal de r con el registro Σ: cada referencia toma el
        último identificador de su tipo; el resto se genera del esquema.

        Con ``allow_missing`` (solo el fuzzer aleatorio, que no comprueba la
        admisibilidad), una referencia sin identificador en Σ se genera del
        esquema como cualquier otro parámetro y no se anota en ``refs``.
        """
        req = Request(op.key, op.method, op.path)
        refs = self._ref_names(op)
        body: Any = None
        if op.request_schema is not None:
            body = self.gen.generate(op.request_schema)
        ctx = reg.context()
        for tau, bindings in op.consumes.items():
            known = tau in ctx
            if not known and not allow_missing:
                raise KeyError(tau)
            if known:
                req.refs[tau] = reg.latest(tau)
            for b in bindings:
                value = req.refs[tau] if known else self.gen.generate(
                    self._binding_schema(op, b.location, b.name))
                if b.location == "path":
                    req.path_params[b.name] = value
                elif isinstance(body, dict):
                    body[b.name] = value
        for p in op.parameters:
            loc, name = p.get("in"), p.get("name")
            if (loc, name) in refs:
                continue
            if loc == "path" or (loc in ("query", "header") and p.get("required")):
                value = self.gen.generate(p.get("schema", {}))
                if loc == "path":
                    req.path_params[name] = value
                elif loc == "query":
                    req.query[name] = value
                else:
                    req.headers[name] = str(value)
        if op.request_schema is not None:
            req.has_body = True
            req.body = body
            req.media = op.request_media
        return req

    # -- variantes ---------------------------------------------------------

    @staticmethod
    def apply(req: Request, param: Param, value: Any) -> Request:
        v = copy.deepcopy(req)
        if param.location == "path":
            v.path_params[param.name] = "null" if value is None else value
        elif param.location == "query":
            v.query[param.name] = "" if value is None else value
        elif param.location == "header":
            v.headers[param.name] = "" if value is None else str(value)
        else:
            if not isinstance(v.body, dict):
                v.body = {}
            v.has_body = True
            v.body[param.name] = value
        return v

    def next_variants(self, op: Operation, req: Request, remaining: int) -> list[tuple[Request, Variant]]:
        """Variantes de una visita: k = min(K_mut, λ_r, B - n) a partir del cursor
        q_r, que avanza a (q_r + k) mod λ_r. Las operaciones DELETE no se mutan."""
        if op.method == "DELETE":
            return []
        lam = self.variant_list(op)
        k = min(self.k_mut, len(lam), max(remaining, 0))
        if k == 0:
            return []
        q = self.cursor.get(op.key, 0)
        out = []
        for j in range(k):
            p, c, v = lam[(q + j) % len(lam)]
            out.append((self.apply(req, p, v), Variant(p, c, v)))
        self.cursor[op.key] = (q + k) % len(lam)
        return out
