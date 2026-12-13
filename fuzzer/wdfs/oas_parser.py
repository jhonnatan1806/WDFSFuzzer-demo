"""M1 ``OASParser``: lectura de OpenAPI e inferencia de V, T, C, P y X.

Implementa la Definición de consumo, producción y eliminación y las reglas
heurísticas de la Sección 4.3 (Inferencia de dependencias desde OpenAPI): tipos,
consumo, producción con sus variantes 3a (identificador escalar) y 3b
(identificador elegido por el cliente), y eliminación.

Alcance: documentos OpenAPI 3.x en YAML o JSON con referencias ``$ref`` internas
(``#/...``). Los cuerpos de solicitud pueden ser JSON o
``application/x-www-form-urlencoded``. Swagger 2.0 y referencias a otros
archivos no están soportados.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .naming import id_prefix, normalize, type_key

HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})  # RFC 9110, sección 9.2.1
MEDIA_JSON = "application/json"
MEDIA_FORM = "application/x-www-form-urlencoded"

# Fuentes del identificador producido (valores de ``Operation.produces``).
# Un nombre de propiedad indica que el identificador viene en esa propiedad del
# cuerpo de la respuesta (regla 3). Además:
ID_WHOLE_BODY = "$cuerpo"  # regla 3a: el cuerpo entero es el identificador
ID_PATH_PREFIX = "$ruta:"  # regla 3b: el valor enviado en ese parámetro de ruta


def path_id_source(param: str) -> str:
    return ID_PATH_PREFIX + param


class SpecError(ValueError):
    """La especificación no se puede procesar."""


# ---------------------------------------------------------------------------
# Resolución de $ref
# ---------------------------------------------------------------------------


class RefResolver:
    """Resuelve referencias ``$ref`` internas bajo demanda.

    La resolución es perezosa (solo el nivel que se consulta) para admitir
    esquemas recursivos, como una categoría que contiene subcategorías.
    """

    def __init__(self, document: dict[str, Any]):
        self.document = document

    def lookup(self, ref: str) -> Any:
        if not ref.startswith("#/"):
            raise SpecError(f"Referencia externa no soportada: {ref}")
        node: Any = self.document
        for token in ref[2:].split("/"):
            token = token.replace("~1", "/").replace("~0", "~")
            if isinstance(node, dict) and token in node:
                node = node[token]
            elif isinstance(node, list) and token.isdigit() and int(token) < len(node):
                node = node[int(token)]
            else:
                raise SpecError(f"Referencia no encontrada: {ref}")
        return node

    def deref(self, node: Any) -> Any:
        """Sigue cadenas de ``$ref`` en el nivel superior de ``node``."""
        seen: set[str] = set()
        while isinstance(node, dict) and "$ref" in node:
            ref = node["$ref"]
            if ref in seen:
                raise SpecError(f"Ciclo de referencias: {ref}")
            seen.add(ref)
            node = self.lookup(ref)
        return node

    def object_properties(self, schema: Any) -> tuple[dict[str, Any], set[str]]:
        """Propiedades y propiedades obligatorias de un esquema de objeto.

        Combina las ramas de ``allOf``. No sigue ``oneOf`` ni ``anyOf``, porque
        en ellas ninguna propiedad está garantizada.
        """
        props: dict[str, Any] = {}
        required: set[str] = set()
        stack = [schema]
        seen: set[int] = set()
        while stack:
            s = self.deref(stack.pop())
            if not isinstance(s, dict) or id(s) in seen:
                continue
            seen.add(id(s))
            props.update(s.get("properties", {}) or {})
            required.update(s.get("required", []) or [])
            stack.extend(s.get("allOf", []) or [])
        return props, required


# ---------------------------------------------------------------------------
# Modelo
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Binding:
    """Lugar de la solicitud donde va el identificador de un tipo consumido."""

    location: str  # "path" o "body"
    name: str


@dataclass
class Operation:
    """Una operación r de V: par (método HTTP, plantilla de ruta)."""

    method: str
    path: str
    operation_id: str
    parameters: list[dict[str, Any]]
    request_schema: Any | None
    request_required: bool
    success_schemas: dict[str, Any]
    request_media: str = MEDIA_JSON
    consumes: dict[str, list[Binding]] = field(default_factory=dict)
    # tipo -> fuente del identificador: propiedad de la respuesta, ID_WHOLE_BODY
    # o ID_PATH_PREFIX + nombre del parámetro de ruta
    produces: dict[str, str] = field(default_factory=dict)
    deletes: frozenset[str] = frozenset()

    @property
    def key(self) -> str:
        return f"{self.method} {self.path}"

    @property
    def is_safe(self) -> bool:
        return self.method in SAFE_METHODS

    @property
    def C(self) -> frozenset[str]:
        return frozenset(self.consumes)

    @property
    def P(self) -> frozenset[str]:
        return frozenset(self.produces)

    @property
    def X(self) -> frozenset[str]:
        return self.deletes

    def __hash__(self) -> int:
        return hash(self.key)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Operation) and other.key == self.key

    def __repr__(self) -> str:
        return f"Operation({self.key})"


@dataclass
class ApiModel:
    """Resultado de M1: V (en el orden del documento), T y el resolvedor."""

    title: str
    openapi_version: str
    servers: list[str]
    operations: list[Operation]
    types: frozenset[str]
    resolver: RefResolver

    def operation(self, key: str) -> Operation:
        for op in self.operations:
            if op.key == key:
                return op
        raise KeyError(key)


# ---------------------------------------------------------------------------
# Utilidades sobre plantillas de ruta
# ---------------------------------------------------------------------------


def _is_param(segment: str) -> bool:
    return len(segment) > 2 and segment.startswith("{") and segment.endswith("}")


def _segments(path: str) -> list[str]:
    return [s for s in path.split("/") if s]


def _param_types(path: str) -> list[tuple[str, str]]:
    """Pares (nombre del parámetro, clave del tipo) para cada parámetro de ruta
    precedido por un segmento fijo."""
    segs = _segments(path)
    out = []
    for i in range(1, len(segs)):
        if _is_param(segs[i]) and not _is_param(segs[i - 1]):
            out.append((segs[i][1:-1], type_key(segs[i - 1])))
    return out


def _last_literal(path: str) -> str | None:
    segs = _segments(path)
    if segs and not _is_param(segs[-1]):
        return segs[-1]
    return None


def _json_schema(content: dict[str, Any] | None) -> Any | None:
    """Esquema del contenido JSON. Si no hay un tipo JSON explícito se acepta
    ``*/*``, que algunos generadores (p. ej. Springfox) emiten para respuestas
    JSON."""
    if not content:
        return None
    wildcard = None
    for media, obj in content.items():
        m = media.split(";")[0].strip().lower()
        if m == "application/json" or m.endswith("+json"):
            return (obj or {}).get("schema")
        if m == "*/*" and wildcard is None:
            wildcard = (obj or {}).get("schema")
    return wildcard


def _request_body(content: dict[str, Any] | None) -> tuple[Any | None, str]:
    """Esquema y tipo de medio del cuerpo de la solicitud: JSON si existe y, si
    no, ``application/x-www-form-urlencoded``."""
    schema = _json_schema(content)
    if schema is not None:
        return schema, MEDIA_JSON
    for media, obj in (content or {}).items():
        if media.split(";")[0].strip().lower() == MEDIA_FORM:
            return (obj or {}).get("schema"), MEDIA_FORM
    return None, MEDIA_JSON


def _is_scalar(resolver: RefResolver, schema: Any) -> bool:
    s = resolver.deref(schema)
    return isinstance(s, dict) and s.get("type") in ("integer", "string")


def _scalar_success(resolver: RefResolver, schemas: dict[str, Any]) -> bool:
    """Regla 3a: alguna respuesta 2xx es un entero o una cadena (el identificador)."""
    return any(_is_scalar(resolver, s) for s in schemas.values())


def _is_success(status: str) -> bool:
    s = str(status).upper()
    return s == "2XX" or (len(s) == 3 and s.startswith("2") and s.isdigit())


KEY_SUFFIXES = ("key", "name", "code")


def is_key_param(param: str, tau: str) -> bool:
    """El parámetro tiene la forma ``<tau>Key``, ``<tau>Name`` o ``<tau>Code``."""
    n = normalize(param)
    return any(n.endswith(suf) and len(n) > len(suf) and type_key(n[: -len(suf)]) == tau
               for suf in KEY_SUFFIXES)


def _identifying_field(resolver: RefResolver, schemas: dict[str, Any], tau: str,
                       consumer_params: frozenset[str] = frozenset(),
                       key_style: bool = False) -> str | None:
    """Propiedad identificadora de ``tau`` en alguna respuesta 2xx.

    Orden de preferencia: (i) una propiedad con el mismo nombre normalizado que
    un parámetro de ruta con el que otras operaciones consumen ``tau`` (p. ej.
    ``username``); (ii) si algún consumidor usa un parámetro ``<tau>Key``,
    ``<tau>Name`` o ``<tau>Code`` (``key_style``), la propiedad con el nombre
    del tipo (p. ej. ``permission`` para ``permissionKey``); (iii) ``<tau>Id``;
    (iv) ``id``.
    """
    for schema in schemas.values():
        props, _ = resolver.object_properties(schema)
        for name in props:
            if normalize(name) in consumer_params:
                return name
    if key_style:
        for schema in schemas.values():
            props, _ = resolver.object_properties(schema)
            for name in props:
                if id_prefix(name) is None and type_key(name) == tau:
                    return name
    generic = None
    for schema in schemas.values():
        props, _ = resolver.object_properties(schema)
        for name in props:
            p = id_prefix(name)
            if p == tau:
                return name
            if p == "" and generic is None:
                generic = name
    return generic


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def load_document(path: str | Path) -> dict[str, Any]:
    text = Path(path).read_text(encoding="utf-8")
    if str(path).lower().endswith(".json"):
        doc = json.loads(text)
    else:
        doc = yaml.safe_load(text)
    if not isinstance(doc, dict):
        raise SpecError("El documento no es un objeto")
    return doc


def parse(source: str | Path | dict[str, Any]) -> ApiModel:
    """Lee una especificación OpenAPI 3.x y aplica las reglas de la Sección 4.3."""
    doc = source if isinstance(source, dict) else load_document(source)
    version = str(doc.get("openapi", ""))
    if not version.startswith("3."):
        raise SpecError(f"Se esperaba OpenAPI 3.x y se encontró {version or doc.get('swagger')!r}")
    resolver = RefResolver(doc)

    # V: operaciones en el orden del documento.
    ops: list[Operation] = []
    for path, item in (doc.get("paths") or {}).items():
        item = resolver.deref(item) or {}
        shared = [resolver.deref(p) for p in item.get("parameters", []) or []]
        for method in HTTP_METHODS:
            if method not in item:
                continue
            raw = item[method] or {}
            params = {(p.get("name"), p.get("in")): p for p in shared}
            for p in raw.get("parameters", []) or []:
                p = resolver.deref(p)
                params[(p.get("name"), p.get("in"))] = p
            body = resolver.deref(raw.get("requestBody")) or {}
            successes = {}
            for status, resp in (raw.get("responses") or {}).items():
                if _is_success(status):
                    schema = _json_schema((resolver.deref(resp) or {}).get("content"))
                    if schema is not None:
                        successes[str(status)] = schema
            m = method.upper()
            req_schema, req_media = _request_body(body.get("content"))
            ops.append(
                Operation(
                    method=m,
                    path=path,
                    operation_id=raw.get("operationId") or f"{m} {path}",
                    parameters=list(params.values()),
                    request_schema=req_schema,
                    request_required=bool(body.get("required", False)),
                    success_schemas=successes,
                    request_media=req_media,
                )
            )

    # Nombres normalizados de los parámetros de ruta con que se consume cada tipo
    # (los usa la regla del identificador según el consumidor).
    consumer_params: dict[str, set[str]] = {}
    key_style: set[str] = set()
    for op in ops:
        for name, tau in _param_types(op.path):
            consumer_params.setdefault(tau, set()).add(normalize(name))
            if is_key_param(name, tau):
                key_style.add(tau)

    def ident(op: Operation, tau: str) -> str | None:
        return _identifying_field(resolver, op.success_schemas, tau,
                                  frozenset(consumer_params.get(tau, ())), tau in key_style)

    # Regla 1: tipos.
    types: set[str] = set()
    for op in ops:
        types.update(t for _, t in _param_types(op.path))
    for op in ops:
        last = _last_literal(op.path)
        if op.method == "POST" and last:
            tau = type_key(last)
            if ident(op, tau) or _scalar_success(resolver, op.success_schemas):
                types.add(tau)
    types.discard("")

    for op in ops:
        # Regla 2: consumo por parámetro de ruta y por propiedad obligatoria del cuerpo.
        for name, tau in _param_types(op.path):
            if tau in types:
                op.consumes.setdefault(tau, []).append(Binding("path", name))
        if op.request_schema is not None:
            props, required = resolver.object_properties(op.request_schema)
            for name in sorted(required):
                tau = id_prefix(name)
                if tau and tau in types and name in props:
                    op.consumes.setdefault(tau, []).append(Binding("body", name))

        if op.is_safe:
            continue  # P(r) = X(r) = conjunto vacío para operaciones seguras.

        # Regla 3: producción (propiedad identificadora) y regla 3a (identificador
        # escalar en el cuerpo de una respuesta de POST).
        last = _last_literal(op.path)
        if last:
            tau = type_key(last)
            if tau in types:
                fld = ident(op, tau)
                if fld:
                    op.produces[tau] = fld
                elif op.method == "POST" and _scalar_success(resolver, op.success_schemas):
                    op.produces[tau] = ID_WHOLE_BODY

        # Regla 4: eliminación.
        if op.method == "DELETE":
            pts = _param_types(op.path)
            segs = _segments(op.path)
            last_param = next((s[1:-1] for s in reversed(segs) if _is_param(s)), None)
            if pts and pts[-1][0] == last_param and pts[-1][1] in types:
                op.deletes = frozenset({pts[-1][1]})

    # Regla 3b: identificador elegido por el cliente. Para cada tipo sin productor,
    # lo produce el POST cuya plantilla termina en un parámetro de ruta precedido
    # por el segmento del tipo; si hay varios, el de plantilla más corta (empate:
    # el primero del documento). Ese POST deja de consumir el tipo.
    produced = {tau for op in ops for tau in op.produces}
    for tau in sorted(types - produced):
        best: Operation | None = None
        for op in ops:
            segs = _segments(op.path)
            pts = _param_types(op.path)
            if (op.method == "POST" and segs and _is_param(segs[-1]) and pts
                    and pts[-1] == (segs[-1][1:-1], tau)
                    and (best is None or len(segs) < len(_segments(best.path)))):
                best = op
        if best is not None:
            param = _segments(best.path)[-1][1:-1]
            best.produces[tau] = path_id_source(param)
            best.consumes.pop(tau, None)

    servers = [s.get("url", "") for s in doc.get("servers", []) or [] if isinstance(s, dict)]
    return ApiModel(
        title=str((doc.get("info") or {}).get("title", "")),
        openapi_version=version,
        servers=servers,
        operations=ops,
        types=frozenset(types),
        resolver=resolver,
    )


def describe(model: ApiModel) -> str:
    lines = [f"{model.title} (OpenAPI {model.openapi_version})",
             f"|V| = {len(model.operations)}, |T| = {len(model.types)}: {sorted(model.types)}", ""]
    for op in model.operations:
        lines.append(
            f"{op.key:45s} C={sorted(op.C)} P={sorted(op.P)} X={sorted(op.X)}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Uso: python -m wdfs.oas_parser <openapi.yaml|json>")
        sys.exit(2)
    print(describe(parse(sys.argv[1])))
