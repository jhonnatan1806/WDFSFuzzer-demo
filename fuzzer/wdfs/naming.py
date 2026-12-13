"""Normalización de nombres para la inferencia de tipos (Sección 4.3 del documento).

La regla del documento dice que los nombres se normalizan "a minúsculas y singular".
Aquí se concreta así:

1. Se pasa a minúsculas y se quitan los caracteres no alfanuméricos
   (``cuenta_id``, ``cuenta-id`` y ``cuentaId`` quedan como ``cuentaid``).
2. Singular: ``-ies`` pasa a ``-y`` (inglés: ``categories``); en otro caso se quita
   una ``s`` final que no forme ``ss``.
3. Se quita una ``e`` final.

El paso 3 hace que el plural español en ``-es`` y su singular coincidan
(``transacciones``/``transaccion``, ``clientes``/``cliente`` dan ``transaccion`` y
``client``). La clave resultante no siempre es una palabra, pero es la misma para
el segmento de ruta y para el prefijo de la propiedad, que es lo que importa al
comparar. Dos palabras distintas con la misma clave (``note``/``not``) se confunden;
es una limitación conocida de la heurística.
"""

from __future__ import annotations

import re

_NO_ALNUM = re.compile(r"[^0-9a-z]")


def normalize(name: str) -> str:
    """Minúsculas y solo caracteres alfanuméricos."""
    return _NO_ALNUM.sub("", name.lower())


def type_key(name: str) -> str:
    """Clave de tipo de recurso de un segmento de ruta o de un prefijo de propiedad."""
    s = normalize(name)
    if len(s) > 3 and s.endswith("ies"):
        s = s[:-3] + "y"
    elif len(s) > 1 and s.endswith("s") and not s.endswith("ss"):
        s = s[:-1]
    if len(s) > 1 and s.endswith("e"):
        s = s[:-1]
    return s


def id_prefix(prop: str) -> str | None:
    """Si ``prop`` tiene la forma ``<tipo>Id``, devuelve la clave del tipo.

    Devuelve ``""`` para la propiedad ``id`` sola y ``None`` si el nombre no
    termina en ``id``.
    """
    s = normalize(prop)
    if not s.endswith("id"):
        return None
    prefix = s[:-2]
    return type_key(prefix) if prefix else ""
