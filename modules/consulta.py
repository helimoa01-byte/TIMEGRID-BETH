"""
Consulta de jornadas y marcaciones.

Responsabilidad: aplicar los filtros del usuario a las tablas ya calculadas.
No modifica nada y no usa Streamlit: recibe datos y filtros, devuelve tablas filtradas.
"""

import pandas as pd

from modules.config import COL_CODIGO, COL_NOMBRE
from modules.data_cleaner import ESTADO_DESCONOCIDO, ESTADO_FALLIDO, ESTADO_NO_CLASIFICABLE, ESTADO_SIN_DEDO
from modules.grid_builder import EVENTOS
from modules.overtime import ResultadoHoras, formatear_minutos

# Atajos para revisar de un vistazo los casos que merecen atención.
# Cada uno es una función que recibe la tabla de registros y devuelve True/False por fila.
REVISIONES = {
    "Todas las marcaciones": lambda r: pd.Series(True, index=r.index),
    "Solo duplicadas": lambda r: r["duplicado"],
    "Solo fallidas (incluye «No puso Ded»)": lambda r: r["estado"].isin([ESTADO_FALLIDO, ESTADO_SIN_DEDO]),
    "Solo no clasificables o desconocidas": lambda r: r["estado"].isin([ESTADO_NO_CLASIFICABLE, ESTADO_DESCONOCIDO]),
}


def _hhmm(h) -> str:
    return "—" if h is None or pd.isna(h) else f"{h.hour:02d}:{h.minute:02d}"


def filtrar_registros(registros: pd.DataFrame, desde=None, hasta=None, tipos=None,
                      resultados=None, revision: str = "Todas las marcaciones") -> pd.DataFrame:
    """
    Filtros de la tabla de marcaciones originales. Un filtro vacío (None o lista vacía) no filtra.
    Todos los filtros se combinan con "y": una fila debe cumplirlos todos.
    """
    mascara = REVISIONES[revision](registros)
    if desde is not None:
        mascara &= registros["fecha"] >= desde
    if hasta is not None:
        mascara &= registros["fecha"] <= hasta
    if tipos:
        mascara &= registros["tipo_original"].isin(tipos)
    if resultados:
        mascara &= registros["resultado"].isin(resultados)
    return registros[mascara]


def tabla_jornadas(grid: pd.DataFrame, horas: ResultadoHoras, desde=None, hasta=None,
                   estados=None, solo_con_observaciones: bool = False) -> pd.DataFrame:
    """
    Una fila por fecha: las 4 marcaciones, el estado, el tiempo posterior y las observaciones.
    Incluye la columna `semaforo` para colorear (la interfaz la separa antes de mostrar).
    """
    t = grid[[COL_CODIGO, COL_NOMBRE, "fecha", "dia"] + EVENTOS
             + ["estado_dia", "observaciones", "semaforo"]].copy()
    for e in EVENTOS:
        t[e] = t[e].map(_hhmm)

    # Une el cálculo del tiempo adicional. Los días sin registros no tienen cálculo y quedan en "—".
    # La búsqueda se hace por (código, fecha): con varios trabajadores, una fecha sola no basta.
    h = horas.dias.set_index([COL_CODIGO, "fecha"])
    claves = list(zip(t[COL_CODIGO], t["fecha"]))
    t["tiempo_posterior"] = [formatear_minutos(h["minutos_definitivos"].get(k)) for k in claves]
    t["tiempo_referencial"] = [formatear_minutos(h["minutos_referenciales"].get(k)) for k in claves]

    mascara = pd.Series(True, index=t.index)
    if desde is not None:
        mascara &= t["fecha"] >= desde
    if hasta is not None:
        mascara &= t["fecha"] <= hasta
    if estados:
        mascara &= t["estado_dia"].isin(estados)
    if solo_con_observaciones:
        mascara &= t["observaciones"] != ""
    columnas = [COL_CODIGO, COL_NOMBRE, "fecha", "dia"] + EVENTOS + ["estado_dia", "tiempo_posterior", "tiempo_referencial",
                                             "observaciones", "semaforo"]
    return t.loc[mascara, columnas].reset_index(drop=True)