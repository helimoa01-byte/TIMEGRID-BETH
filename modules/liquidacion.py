"""
Liquidación mensual con redondeo DIARIO de los importes.

Responsabilidad: reunir el cálculo diario de horas_extra.py en una liquidación por trabajador y mes.
Este módulo NO redondea: los importes ya llegan redondeados desde cada día.

Etapas del cálculo (ver docs/reglas_horas_extra.md, sección 3):

    marcaciones HH:MM ──► minutos reales (enteros)                          NO se redondea
    remuneración ÷ 240 ──► valor hora (Decimal exacto)                      NO se redondea
    minutos × valor hora × (1 + recargo) ──► importe exacto del día          NO se redondea
    ┌──────────────────────────────────────────────────────────────────────────────┐
    │ importe del día, por concepto ──► 2 decimales (modules/redondeo.py)  ◄── AQUÍ │
    └──────────────────────────────────────────────────────────────────────────────┘
    total mensual de cada concepto = SUMA de los importes diarios ya redondeados
    total del mes = suma de los conceptos

Regla: tercer decimal ≥ 5 → se sube el segundo; < 5 → se mantiene.  12.345 → 12.35 · 12.344 → 12.34
Como cada día se redondea, el total del mes puede diferir unos centavos de la suma exacta; esa
diferencia se informa (columna total_exacto) para que se pueda auditar.
"""

from decimal import Decimal

import pandas as pd

from modules.config import COL_CODIGO, COL_NOMBRE
from modules.horas_extra import EST_CALCULADO, EST_EXCLUIDO, EST_REVISION
from modules.redondeo import CENTAVO, redondear  # noqa: F401  (se reexporta por compatibilidad)

CONCEPTOS = [   # (columna de minutos, columna de valor diario, nombre)
    ("min_supl_50", "valor_supl_50", "Suplementarias 50 %"),
    ("min_supl_100", "valor_supl_100", "Suplementarias 100 %"),
    ("min_extra_100", "valor_extra_100", "Extraordinarias 100 %"),
]

LIQ_COMPLETA = "Completa"
LIQ_PARCIAL = "Parcial"          # hay jornadas del mes que requieren revisión: podrían faltar horas
LIQ_INCOMPLETA = "Incompleta"    # hay jornadas calculadas sin remuneración: faltan valores


def _suma_decimal(serie: pd.Series) -> Decimal | None:
    """Suma exacta de los Decimal presentes; None si no hay ninguno."""
    valores = [v for v in serie if v is not None and not (not isinstance(v, Decimal) and pd.isna(v))]
    return sum(valores, Decimal(0)) if valores else None


def _texto_remuneraciones(serie: pd.Series) -> str:
    """'817.00' o, si cambió dentro del mes, '817.00 → 901.50'."""
    distintas = list(dict.fromkeys(v for v in serie if v is not None and not pd.isna(v)))
    return " → ".join(f"{v:,.2f}" for v in distintas)


def liquidar(dias: pd.DataFrame) -> pd.DataFrame:
    """
    Una fila por trabajador y mes con horas, valores EXACTOS y valores REDONDEADOS.
    `dias` es ResultadoHorasExtra.dias (todas las jornadas, también las de revisión y excluidas,
    para poder contar cuántas quedaron fuera).
    """
    columnas = [COL_CODIGO, COL_NOMBRE, "anio", "mes", "jornadas_calculadas", "jornadas_revision",
                "jornadas_excluidas", "jornadas_sin_remuneracion", "remuneracion"]
    for mins, val, _ in CONCEPTOS:
        columnas += [mins, val + "_exacto", val]
    columnas += ["total_exacto", "total", "estado_liquidacion", "observacion"]
    if dias.empty:
        return pd.DataFrame(columns=columnas)

    d = dias.copy()
    d["anio"] = d["fecha"].map(lambda f: f.year)
    d["mes"] = d["fecha"].map(lambda f: f.month)

    filas = []
    for (codigo, nombre, anio, mes), g in d.groupby([COL_CODIGO, COL_NOMBRE, "anio", "mes"], sort=True):
        calc = g[g["estado"] == EST_CALCULADO]
        fila = {
            COL_CODIGO: codigo, COL_NOMBRE: nombre, "anio": anio, "mes": mes,
            "jornadas_calculadas": len(calc),
            "jornadas_revision": int((g["estado"] == EST_REVISION).sum()),
            "jornadas_excluidas": int((g["estado"] == EST_EXCLUIDO).sum()),
            "jornadas_sin_remuneracion": int(calc["remuneracion"].isna().sum()),
            "remuneracion": _texto_remuneraciones(calc["remuneracion"]),
        }
        redondeados = []
        for mins, val, _ in CONCEPTOS:
            fila[mins] = int(calc[mins].fillna(0).sum())
            fila[val + "_exacto"] = _suma_decimal(calc[val + "_exacto"])   # referencia para auditar
            fila[val] = _suma_decimal(calc[val])          # suma de importes diarios YA redondeados
            if fila[val] is not None:
                redondeados.append(fila[val])
        fila["total_exacto"] = _suma_decimal(pd.Series([fila[v + "_exacto"] for _, v, _ in CONCEPTOS]))
        fila["total"] = sum(redondeados, Decimal(0)) if redondeados else None

        obs = []
        if fila["jornadas_sin_remuneracion"]:
            estado = LIQ_INCOMPLETA
            obs.append(f"{fila['jornadas_sin_remuneracion']} jornada(s) calculada(s) sin remuneración registrada")
        elif fila["jornadas_revision"]:
            estado = LIQ_PARCIAL
        else:
            estado = LIQ_COMPLETA
        if fila["jornadas_revision"]:
            obs.append(f"{fila['jornadas_revision']} jornada(s) requieren revisión y no están incluidas")
        fila["estado_liquidacion"] = estado
        fila["observacion"] = "; ".join(obs)
        filas.append(fila)
    return pd.DataFrame(filas, columns=columnas)


def totales(liquidacion: pd.DataFrame) -> dict:
    """Totales del período mostrado (suma de los meses ya redondeados)."""
    if liquidacion.empty:
        return {"total": None, "meses": 0, "meses_incompletos": 0, "meses_parciales": 0,
                **{m: 0 for m, _, _ in CONCEPTOS}}
    return {
        "total": _suma_decimal(liquidacion["total"]),
        "meses": len(liquidacion),
        "meses_incompletos": int((liquidacion["estado_liquidacion"] == LIQ_INCOMPLETA).sum()),
        "meses_parciales": int((liquidacion["estado_liquidacion"] == LIQ_PARCIAL).sum()),
        **{m: int(liquidacion[m].sum()) for m, _, _ in CONCEPTOS},
    }
