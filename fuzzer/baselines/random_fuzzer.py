"""Fuzzer aleatorio: estrategia de comparación sin grafo ni prioridad.

Sustituye M4 por un selector aleatorio y conserva M3, M5 y M6, de modo que
comparte con W-DFS el generador de solicitudes, el mutador, el oráculo y el
conteo del presupuesto.

Agrupamiento en secuencias: el fuzzer envía
secuencias de longitud a lo sumo L_max. Cada secuencia parte del registro
vacío Σ_ε y en cada paso:

1. elige una operación de V con probabilidad uniforme, sin comprobar la
   admisibilidad ni usar el grafo;
2. envía su solicitud nominal con profundidad d = posición en la secuencia;
   las referencias con identificador en Σ toman el último, las demás se
   generan del esquema;
3. si la respuesta no es 2xx, la secuencia termina (concluida inválida);
4. si es 2xx, actualiza Σ, envía las variantes mutadas igual que W-DFS y, si
   d = L_max, la secuencia termina (concluida válida); si no, sigue.

Con esto cada solicitud de exploración tiene el mismo significado de d_i que
en W-DFS y la TSV se calcula con la misma fórmula sobre la traza. El fuzzer
aleatorio no rehidrata: cada secuencia es nueva y no retoma un prefijo.
"""

from __future__ import annotations

import random

from wdfs.mutator import BoundedStateMutator
from wdfs.oas_parser import ApiModel
from wdfs.oracle import EXP, MUT, FaultOracleLogger
from wdfs.state import Registry


class RandomFuzzer:
    def __init__(self, model: ApiModel, mutator: BoundedStateMutator,
                 oracle: FaultOracleLogger, l_max: int, rng: random.Random):
        if l_max < 1:
            raise ValueError("L_max debe ser al menos 1")
        self.ops = list(model.operations)
        self.M5 = mutator
        self.M6 = oracle
        self.l_max = l_max
        self.rng = rng
        self.registry = Registry()
        self.sequences = 0

    def run(self) -> None:
        M6, reg = self.M6, self.registry
        if not self.ops:
            M6.log_event("sin_operaciones")
            return
        while not M6.exhausted:
            reg.reset()
            self.sequences += 1
            seq: list[str] = []
            for d in range(1, self.l_max + 1):
                if M6.exhausted:
                    return
                r = self.rng.choice(self.ops)
                ctx = reg.context()
                seq.append(r.key)
                req = self.M5.nominal(r, reg, allow_missing=True)
                resp = M6.send(req, EXP, d, sequence=list(seq))
                M6.count_exploration(r.key, ctx, resp.ok)
                if not resp.ok:
                    break
                missing = reg.apply(r, req, resp)
                if missing:
                    M6.log_event("identificador_ausente", op=r.key, tipos=sorted(missing))
                if r.method != "DELETE":
                    for vreq, var in self.M5.next_variants(r, req, M6.remaining):
                        M6.send(vreq, MUT, d, sequence=list(seq), origin=var.origin)
