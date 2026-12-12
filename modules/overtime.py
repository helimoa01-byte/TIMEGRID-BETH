"""
Cálculo del tiempo posterior al horario de salida.

Responsabilidad: por cada jornada, medir cuánto tiempo pasó entre la hora de salida
establecida (16:30) y la marcación de SALIDA del Grid.

    Tiempo posterior = MAX(0, hora de salida - 16:30)

IMPORTANTE: esto NO son "horas suplementarias" ni "extraordinarias" reconocidas. Aquí solo se
mide tiempo transcurrido después de las 16:30. Que ese tiempo se reconozca como suplementario
depende de autorizaciones y reglas laborales que este programa no conoce.

Un día solo recibe cálculo DEFINITIVO si no hay dudas sobre él:
    - la jornada tiene sus 4 marcaciones, y
    - ningún evento tiene más de una marcación válida (no hay ambigüedad; ver AMBIGUEDAD_BLOQUEA
      en config.py para elegir entre "cualquier evento" o "solo la salida"), y
    - los horarios del día no son inconsistentes.
Si hay hora de salida pero el día no cumple eso, se muestra un valor REFERENCIAL aparte
(nunca se suma al total definitivo). Si no hay salida válida, no se calcula nada.
"""

from dataclasses import dataclass, field

import pandas as pd

from modules.config import AMBIGUEDAD_BLOQUEA, CLAVE_JORNADA, COL_CODIGO, COL_NOMBRE, HORA_SALIDA
from modules.grid_builder import EVENTOS
from modules.validation import (
    DIA_COMPLETO,
    DIA_DESCANSO,
    DIA_SIN_REGISTROS,
    NOV_INCONSISTENTE,
    NOV_MULTIPLE,
    ResultadoValidacion,
)

# Estados del cálculo de cada jornada
CALC_DEFINITIVO = "Definitivo"
CALC_NO_DEFINITIVO = "No definitivo"
CALC_SIN_SALIDA = "Sin salida válida"

SEMAFORO_CALCULO = {CALC_DEFINITIVO: "verde", CALC_NO_DEFINITIVO: "amarillo", CALC_SIN_SALIDA: "gris"}

SALIDA = "Salida jornada"
MINUTOS_SALIDA = HORA_SALIDA.hour * 60 + HORA_SALIDA.minute      # 16:30 -> 990


@dataclass
class ResultadoHoras:
    dias: pd.DataFrame
    resumen: dict = field(default_factory=dict)


def minutos_posteriores(hora) -> int:
    """Minutos transcurridos después de la hora de salida. Nunca negativo: MAX(0, ...)."""
    return max(0, hora.hour * 60 + hora.minute - MINUTOS_SALIDA)


def formatear_minutos(minutos) -> str:
    """90 -> '1:30'. Las horas pueden pasar de 24 en un acumulado, por eso no se usa datetime."""
    if pd.isna(minutos):
        return "—"
    return f"{int(minutos) // 60}:{int(minutos) % 60:02d}"


def calcular_horas(grid: pd.DataFrame, validacion: ResultadoValidacion) -> ResultadoHoras:
    """
    `grid`: salida de grid_builder.construir_grid().
    `validacion`: la validación hecha con los mismos registros.
    Analiza solo los días que tienen registros; los días sin registros no son jornadas.
    """
    # Fechas con ambigüedad o inconsistencias, sacadas de las novedades ya detectadas
    nov = validacion.novedades
    varias = nov[nov["tipo"] == NOV_MULTIPLE]
    if AMBIGUEDAD_BLOQUEA == "salida":
        # El detalle de la novedad empieza con el nombre del evento ("Salida jornada: 2 marcaciones...")
        varias = varias[varias["detalle"].str.startswith(SALIDA + ":")]
    elif AMBIGUEDAD_BLOQUEA != "cualquiera":
        raise ValueError(f"AMBIGUEDAD_BLOQUEA debe ser 'cualquiera' o 'salida', no {AMBIGUEDAD_BLOQUEA!r}")
    # Conjuntos de jornadas (código, fecha): una ambigüedad de un trabajador no afecta a otro
    con_varias = set(zip(varias[COL_CODIGO], varias["fecha"]))
    incons = nov[nov["tipo"] == NOV_INCONSISTENTE]
    inconsistentes = set(zip(incons[COL_CODIGO], incons["fecha"]))

    filas = []
    # Se omiten los días sin ninguna marcación (laborables o de descanso): no hay salida que medir
    for f in grid[~grid["estado_dia"].isin([DIA_SIN_REGISTROS, DIA_DESCANSO])].to_dict("records"):
        jornada = (f[COL_CODIGO], f["fecha"])
        salida = f[SALIDA]
        hay_salida = not pd.isna(salida)

        # Razones por las que el día NO puede ser definitivo
        motivos = []
        # La completitud la decide validation.py (en días de descanso el almuerzo es opcional)
        faltan = [] if f["estado_dia"] == DIA_COMPLETO else [e for e in EVENTOS if pd.isna(f[e])]
        if faltan:
            motivos.append("Faltan marcaciones: " + ", ".join(faltan))
        if jornada in con_varias:
            motivos.append("Hay más de una marcación válida para el evento de salida"
                           if AMBIGUEDAD_BLOQUEA == "salida"
                           else "Hay más de una marcación válida para un mismo evento")
        if jornada in inconsistentes:
            motivos.append("Horarios inconsistentes")

        if not hay_salida:
            estado = CALC_SIN_SALIDA
            motivos.insert(0, "No hay una marcación de salida válida")
        elif motivos:
            estado = CALC_NO_DEFINITIVO
        else:
            estado = CALC_DEFINITIVO

        minutos = minutos_posteriores(salida) if hay_salida else None
        filas.append({
            COL_CODIGO: f[COL_CODIGO],
            COL_NOMBRE: f[COL_NOMBRE],
            "fecha": f["fecha"],
            "dia": f["dia"],
            "salida_jornada": salida if hay_salida else None,
            "id_salida_jornada": f["id_salida_jornada"],
            "estado_calculo": estado,
            "minutos_definitivos": minutos if estado == CALC_DEFINITIVO else None,
            "minutos_referenciales": minutos if estado == CALC_NO_DEFINITIVO else None,
            "motivo": " | ".join(motivos),
            "semaforo": SEMAFORO_CALCULO[estado],
            # Calendario, si el Grid lo trae: horas_extra.py decidirá con esto qué es extraordinario
            "tipo_dia": f.get("tipo_dia", ""),
            "incluir_calculo": f.get("incluir_calculo"),
        })

    dias = pd.DataFrame(filas, columns=[
        COL_CODIGO, COL_NOMBRE, "fecha", "dia", "salida_jornada", "id_salida_jornada", "estado_calculo",
        "minutos_definitivos", "minutos_referenciales", "motivo", "semaforo", "tipo_dia", "incluir_calculo",
    ])
    dias["minutos_definitivos"] = dias["minutos_definitivos"].astype("Int64")
    dias["minutos_referenciales"] = dias["minutos_referenciales"].astype("Int64")
    # Acumulado: suma corrida SOLO de los días definitivos (los demás aportan 0).
    # Se reinicia con cada trabajador: groupby(código).cumsum() suma por separado cada persona.
    dias = dias.sort_values(CLAVE_JORNADA).reset_index(drop=True)
    dias["acumulado_minutos"] = (
        dias["minutos_definitivos"].fillna(0).groupby(dias[COL_CODIGO]).cumsum().astype("Int64")
    )

    definitivos = dias["estado_calculo"] == CALC_DEFINITIVO
    total = int(dias["minutos_definitivos"].sum())
    referencial = int(dias["minutos_referenciales"].sum())
    resumen = {
        "dias_analizados": len(dias),
        "dias_definitivos": int(definitivos.sum()),
        "dias_no_definitivos": int((dias["estado_calculo"] == CALC_NO_DEFINITIVO).sum()),
        "dias_sin_salida": int((dias["estado_calculo"] == CALC_SIN_SALIDA).sum()),
        "dias_definitivos_con_tiempo": int((dias["minutos_definitivos"].fillna(0) > 0).sum()),
        "total_minutos": total,
        "total_texto": formatear_minutos(total),
        "referencial_minutos": referencial,
        "referencial_texto": formatear_minutos(referencial),
    }
    return ResultadoHoras(dias, resumen)


def vista_horas(dias: pd.DataFrame) -> pd.DataFrame:
    """Texto listo para mostrar en tabla (la fecha se queda como fecha para ordenar bien)."""
    v = pd.DataFrame({
        COL_CODIGO: dias[COL_CODIGO],
        COL_NOMBRE: dias[COL_NOMBRE],
        "fecha": dias["fecha"],
        "dia": dias["dia"],
        "salida_jornada": dias["salida_jornada"].map(
            lambda h: "—" if h is None or pd.isna(h) else f"{h.hour:02d}:{h.minute:02d}"),
        "estado_calculo": dias["estado_calculo"],
        "tiempo_posterior": dias["minutos_definitivos"].map(formatear_minutos),
        "tiempo_referencial": dias["minutos_referenciales"].map(formatear_minutos),
        "acumulado_definitivo": dias["acumulado_minutos"].map(formatear_minutos),
        "motivo": dias["motivo"],
    })
    return v