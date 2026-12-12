"""
Selección de períodos: año y mes.

Responsabilidad: saber qué años y meses existen en los PDF cargados y recortar las
marcaciones a un período, SIN borrar las demás (el lote completo sigue en memoria;
filtrar es solo "mirar una parte").

Idea clave — el rango de revisión:
    validation.py busca "días laborables sin marcaciones" dentro de un rango de fechas.
    Si solo se mira marzo, ese rango debe ser marzo COMPLETO; si no, un trabajador que empezó
    a marcar el día 4 "perdería" los días 1 al 3 sin aviso. Pero tampoco se puede salir de lo
    que cubre su reporte: antes del primer día del PDF, el reporte no dice nada.
    Por eso el rango es la INTERSECCIÓN de:   [inicio del mes, fin del mes]
                                           ∩  [primer día del reporte, último día del reporte]
"""

import calendar
from datetime import date
from typing import NamedTuple

import pandas as pd

from modules.config import COL_CODIGO, COL_NOMBRE


class RangoRevision(NamedTuple):
    """Dónde buscar días sin marcaciones de UN trabajador. Es una tupla con nombres:
    se puede usar como rango.desde o desempaquetar:  desde, hasta, nombre = rango"""
    desde: date
    hasta: date
    nombre: str

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


def nombre_mes(mes: int) -> str:
    """3 -> 'marzo'  (la lista empieza en 0, los meses en 1: por eso mes - 1)."""
    return MESES[mes - 1]


def periodos_disponibles(registros: pd.DataFrame) -> dict[int, list[int]]:
    """
    {año: [meses con marcaciones]} ordenado. Ejemplo: {2024: [1, 2, ..., 12], 2025: [1, 2, 3, 4, 5]}
    """
    if registros.empty:
        return {}
    pares = sorted({(f.year, f.month) for f in registros["fecha"]})
    resultado: dict[int, list[int]] = {}
    for anio, mes in pares:
        resultado.setdefault(anio, []).append(mes)
    return resultado


def limites_periodo(anio: int | None, mes: int | None) -> tuple[date, date] | None:
    """
    Primer y último día del período. None = sin filtro.
        (2024, 2)    -> (2024-02-01, 2024-02-29)    calendar.monthrange sabe que 2024 es bisiesto
        (2024, None) -> (2024-01-01, 2024-12-31)
    """
    if anio is None:
        return None
    if mes is None:
        return date(anio, 1, 1), date(anio, 12, 31)
    ultimo_dia = calendar.monthrange(anio, mes)[1]
    return date(anio, mes, 1), date(anio, mes, ultimo_dia)


def filtrar_periodo(registros: pd.DataFrame, anio: int | None, mes: int | None) -> pd.DataFrame:
    """Solo las marcaciones del período. El DataFrame original NO se modifica."""
    limites = limites_periodo(anio, mes)
    if limites is None:
        return registros
    inicio, fin = limites
    return registros[(registros["fecha"] >= inicio) & (registros["fecha"] <= fin)]


def rangos_revision(registros_completos: pd.DataFrame, anio: int | None,
                    mes: int | None) -> dict[str, RangoRevision]:
    """
    {código: RangoRevision(desde, hasta, nombre)}: dónde buscar días laborables sin marcaciones para cada trabajador.
    Se calcula con TODAS las marcaciones del trabajador (no solo las del período), porque hay
    que saber dónde empieza y termina su reporte.
    Incluye a los trabajadores que NO marcaron en el período pero cuyo reporte sí lo cubre
    (p. ej., vacaciones todo el mes): así aparecen con sus días sin registros en vez de desaparecer.
    Sin período elegido devuelve {} y validation.py usa su comportamiento de siempre.
    """
    limites = limites_periodo(anio, mes)
    if limites is None:
        return {}
    inicio, fin = limites
    rangos = {}
    for codigo, g in registros_completos.groupby(COL_CODIGO):
        desde, hasta = max(inicio, g["fecha"].min()), min(fin, g["fecha"].max())
        if desde <= hasta:                       # el reporte sí cubre (parte de) este período
            rangos[codigo] = RangoRevision(desde, hasta, g[COL_NOMBRE].iloc[0])
    return rangos


def describir_periodo(anio: int | None, mes: int | None) -> str:
    """Texto para títulos y nombres de archivo: 'todo el período', '2024', 'marzo 2024'."""
    if anio is None:
        return "todo el período"
    if mes is None:
        return str(anio)
    return f"{nombre_mes(mes)} {anio}"
