# Campaña piloto (Swagger Petstore, 2026-11-14)

Calibración de $B$, $L_{\max}$ y los coeficientes de $W$ en la API piloto, para no ajustar los parámetros con las APIs de evaluación. Protocolo del 2026-11-14, descrito en `scripts/piloto.py`. Todas las campañas usan $K_{\mathrm{mut}} = 5$ y parten de la API recién reiniciada.

Entorno: Windows 11, Python 3.12.10, Docker 29.9.3, Petstore 1.0.29 en un contenedor local, con las otras APIs detenidas.

## Etapa 1: presupuesto $B$ (`etapa1.csv`)

Las tres estrategias con $B = 20\,000$, $L_{\max} = 5$ y semillas 1 a 3.

| Estrategia | $N_{500}$ | Firmas | Ops. 2xx | TSNV | Última firma nueva | Última op. nueva |
|---|---|---|---|---|---|---|
| W-DFS | 10 | 9 | 14 | 0.724 | 126 | 118 |
| DFS | 16 | 8 | 13 | 0.708 | 146 | 487 |
| Aleatorio | 25 (15 a 45) | 11 | 13 a 14 | 0.521 a 0.531 | 207, 276 y 1913 | 143 a 746 |

Valores por campaña en el CSV; en W-DFS y DFS las tres semillas dan los mismos valores. Ninguna estrategia encuentra firmas ni operaciones nuevas después de la solicitud 1913. Con el criterio del protocolo (punto de saturación redondeado hacia arriba) se elige **$B = 2000$**.

## Etapa 2: profundidad $L_{\max}$ (`etapa2.csv`)

W-DFS con $B = 2000$, $L_{\max} \in \{3, 5, 7\}$ y semillas 1 a 3.

| $L_{\max}$ | $N_{500}$ | Firmas | Ops. 2xx | Prof. válida | TSNV |
|---|---|---|---|---|---|
| 3 | 10 | 8 | 13 | 3 | 0.788 |
| 5 | 10 | 9 | 14 | 5 | 0.750 |
| 7 | 10 | 9 | 14 | 7 | 0.737 |

Las firmas y las operaciones con 2xx dejan de crecer en $L_{\max} = 5$. La profundidad válida no sirve como criterio porque siempre alcanza $L_{\max}$. Se elige **$L_{\max} = 5$**.

## Etapa 3: coeficientes (`etapa3.csv`)

W-DFS con $B = 2000$, $L_{\max} = 5$ y semillas 1 a 5. Las ablaciones ponen un coeficiente en 0 y reescalan los otros tres de la base para que sumen 1.

| Configuración | $(\alpha, \beta, \gamma, \delta)$ | $N_{500}$ | Firmas | Ops. 2xx | TSNV |
|---|---|---|---|---|---|
| base | (0.4, 0.3, 0.2, 0.1) | 10 | 9 | 14 | 0.750 |
| iguales | (0.25, 0.25, 0.25, 0.25) | 10 | 9 | 14 | 0.750 |
| sin_H | (0, 0.5, 0.333, 0.167) | 36 | 8 | 13 | 0.712 |
| sin_F | (0.571, 0, 0.286, 0.143) | 10 | 9 | 14 | 0.740 |
| sin_N | (0.5, 0.375, 0, 0.125) | 10 | 7 | 13 | 0.749 |
| sin_R | (0.444, 0.333, 0.222, 0) | 10 | 7 | 13 | 0.740 |

Las cinco semillas de cada configuración dan los mismos valores (salvo $T_{500}$). Por $N_{500}$ empatan todas menos `sin_H`; por firmas siguen empatadas base, iguales y `sin_F`. Como el protocolo no resuelve ese empate, **se mantiene la configuración base**.

Lo que sí se observa: quitar $H$ retrasa el primer HTTP 500 (36 frente a 10 solicitudes), y quitar $N$ o $R$ reduce las firmas de 9 a 7. Quitar $F$ no cambia nada en Petstore con este presupuesto. Son observaciones de una API pequeña y una sola ejecución efectiva por configuración, no pruebas de PI4.

## Observaciones para el autor

**Nota del 2026-11-15.** El piloto se ejecutó con la versión de M4 que desempataba por el orden lexicográfico. Después se cambió al orden al azar por semilla (punto 18 de `fases.md`). No se repite: $B$ y $L_{\max}$ salieron de la saturación de las curvas, y la etapa 3 no distinguió entre configuraciones. Con el orden nuevo, en Petstore y features-service las semillas 1 a 3 dan trazas distintas tanto en W-DFS como en DFS (comprobación del 2026-11-15, $B = 2000$, $L_{\max} = 5$).

1. **W-DFS y DFS son deterministas en Petstore.** La semilla solo cambia los valores generados; Petstore acepta casi cualquier valor, así que el recorrido y las métricas salen idénticos en todas las semillas. Con $M$ repeticiones idénticas no hay dispersión, y Mann-Whitney y $\hat{A}_{12}$ quedarían determinados por una sola ejecución (ver `fases.md`).
2. **$B = 2000$ se calibró en la API más pequeña.** features-service y user-management tienen más aristas; conviene comprobar en las campañas definitivas que sus curvas también saturan antes de $B$.
3. En la etapa 3, las 5 campañas de `sin_R` fallaron la primera vez porque el script redondeaba los coeficientes a 6 decimales y M4 exige que sumen 1; se corrigió y se repitieron. No afecta a las demás.
