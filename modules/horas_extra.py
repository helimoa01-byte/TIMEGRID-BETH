"""
Cálculo legal de horas suplementarias y extraordinarias — Código del Trabajo del Ecuador.

Las reglas, sus artículos y sus fuentes están documentados en docs/reglas_horas_extra.md.
Resumen:
    - Día laborable: lo trabajado por encima de 8 h efectivas son horas SUPLEMENTARIAS
      (art. 47 y 55). Recargo según la hora del reloj: 50 % de 06:00 a 24:00, 100 % de 00:00 a 06:00.
    - Día de descanso incluido en el cálculo (sábado, domingo, feriado...): todas las horas
      trabajadas son EXTRAORDINARIAS con 100 % (art. 55 num. 4).
    - Valor hora = remuneración mensual vigente ÷ 240.

Relación con overtime.py: overtime.py mide el tiempo después de las 16:30 (permanencia).
Este módulo NO lo usa: la clasificación legal sale del tiempo efectivo trabajado.

Redondeo (decisión del usuario): se redondea el IMPORTE DIARIO de cada concepto a 2 decimales
(modules/redondeo.py). Las horas y minutos nunca se redondean. Por cada concepto el día guarda:
    valor_supl_50_exacto  ->  importe sin redondear (para auditar)
    valor_supl_50         ->  importe redondeado a centavos (el que se paga y se suma en el mes)
y valor_total = suma de los tres importes ya redondeados.
"""

from dataclasses import dataclass, field
from datetime import time
from decimal import Decimal

import pandas as pd

from modules.calendario import TIPO_FERIADO_LOCAL, TIPO_FERIADO_NACIONAL, TIPO_LABORABLE, TIPO_TRASLADADO
from modules.config import CLAVE_JORNADA, COL_CODIGO, COL_NOMBRE
from modules.grid_builder import EVENTOS
from modules.redondeo import redondear
from modules.remuneraciones import remuneracion_en
from modules.validation import (
    DIA_COMPLETO, DIA_DESCANSO, DIA_SIN_REGISTROS, NOV_INCONSISTENTE, NOV_MULTIPLE, ResultadoValidacion,
)

INGRESO, SALIDA_ALM, ENTRADA_ALM, SALIDA = EVENTOS


@dataclass(frozen=True)
class ParametrosLegales:
    """
    Valores legales usados en el cálculo. `frozen=True`: no se pueden modificar por accidente
    una vez creados; para otro criterio se crea un objeto nuevo:  ParametrosLegales(divisor_hora=160)
    """
    jornada_maxima_min: int = 480                    # Art. 47: 8 horas diarias
    limite_supl_dia_min: int = 240                   # Art. 55 num. 1: 4 horas al día
    limite_supl_semana_min: int = 720                # Art. 55 num. 1: 12 horas a la semana
    divisor_hora: int = 240                          # Criterio del Ministerio del Trabajo (no está en el Código)
    recargo_supl_diurno: Decimal = Decimal("0.50")   # Art. 55 num. 2: de 06:00 a 24:00
    recargo_supl_madrugada: Decimal = Decimal("1.00")  # Art. 55 num. 2: de 00:00 a 06:00
    recargo_extraordinarias: Decimal = Decimal("1.00")  # Art. 55 num. 4: sábado, domingo (y feriados)
    inicio_madrugada_min: int = 0                    # 00:00
    fin_madrugada_min: int = 360                     # 06:00
    inicio_nocturno_min: int = 19 * 60               # Art. 49: 19:00 (solo informativo)
    descanso_minimo_min: int = 30                    # Art. 57 (solo informativo)


PARAMETROS = ParametrosLegales()

REG_SUPLEMENTARIAS = "Laborable · suplementarias"
REG_EXTRAORDINARIAS = "Descanso · extraordinarias"
REG_EXCLUIDO = "Excluido del cálculo"

EST_CALCULADO = "Calculado"
EST_REVISION = "Requiere revisión"
EST_EXCLUIDO = "Excluido"

SEMAFORO = {EST_CALCULADO: "verde", EST_REVISION: "gris", EST_EXCLUIDO: "gris"}

COLUMNAS_DIAS = [
    COL_CODIGO, COL_NOMBRE, "fecha", "dia", "tipo_dia", "regimen", "estado",
    "minutos_trabajados", "minutos_almuerzo",
    "min_supl_50", "min_supl_100", "min_extra_100", "minutos_nocturnos",
    "remuneracion", "valor_hora",
    "valor_supl_50_exacto", "valor_supl_100_exacto", "valor_extra_100_exacto", "valor_total_exacto",
    "valor_supl_50", "valor_supl_100", "valor_extra_100", "valor_total",
    "base_legal", "motivo", "alertas", "semaforo",
]


@dataclass
class ResultadoHorasExtra:
    dias: pd.DataFrame                       # una fila por jornada con marcaciones
    parametros: ParametrosLegales
    resumen: dict = field(default_factory=dict)


# ----------------------------------------------------------------------------
# Herramientas de tiempo: todo se pasa a "minutos desde la medianoche"
# ----------------------------------------------------------------------------
def a_minutos(t: time) -> int:
    """time(16, 30) -> 990. Los segundos se ignoran: las marcaciones vienen en HH:MM."""
    return t.hour * 60 + t.minute


def solapamiento(a: int, b: int, c: int, d: int) -> int:
    """Minutos en común entre [a, b) y [c, d).  Ej.: [600, 700) y [650, 800) -> 50"""
    return max(0, min(b, d) - max(a, c))


def tramos_trabajados(fila) -> list[tuple[int, int]]:
    """
    Intervalos de trabajo del día, en minutos. Con almuerzo marcado: dos tramos; sin almuerzo: uno.
        Ingreso 07:50, almuerzo 12:02-12:19, salida 17:40  ->  [(470, 722), (739, 1060)]
    """
    ingreso, salida = a_minutos(fila[INGRESO]), a_minutos(fila[SALIDA])
    if pd.notna(fila[SALIDA_ALM]) and pd.notna(fila[ENTRADA_ALM]):
        return [(ingreso, a_minutos(fila[SALIDA_ALM])), (a_minutos(fila[ENTRADA_ALM]), salida)]
    return [(ingreso, salida)]


def exceso_sobre_jornada(tramos: list[tuple[int, int]], maximo: int) -> list[tuple[int, int]]:
    """
    Partes de los tramos que quedan DESPUÉS de completar `maximo` minutos trabajados.
        tramos [(480, 720), (780, 1110)] (4 h + 5.5 h), máximo 480 -> [(1020, 1110)]  (17:00-18:30)
    """
    acumulado, exceso = 0, []
    for inicio, fin in tramos:
        duracion = fin - inicio
        if acumulado + duracion > maximo:
            desde = inicio + max(0, maximo - acumulado)
            exceso.append((desde, fin))
        acumulado += duracion
    return exceso


def dividir_por_franja(tramos: list[tuple[int, int]], p: ParametrosLegales) -> tuple[int, int]:
    """(minutos de 06:00 a 24:00, minutos de 00:00 a 06:00) dentro de los tramos."""
    madrugada = sum(solapamiento(a, b, p.inicio_madrugada_min, p.fin_madrugada_min) for a, b in tramos)
    total = sum(b - a for a, b in tramos)
    return total - madrugada, madrugada


def minutos_nocturnos(tramos: list[tuple[int, int]], p: ParametrosLegales) -> int:
    """Minutos trabajados entre 19:00 y 06:00 (art. 49). Solo se informan."""
    return sum(solapamiento(a, b, 0, p.fin_madrugada_min) + solapamiento(a, b, p.inicio_nocturno_min, 1440)
               for a, b in tramos)


def valor(minutos: int, valor_hora: Decimal | None, recargo: Decimal) -> Decimal | None:
    """minutos / 60 × valor hora × (1 + recargo), sin redondear. None si falta la remuneración."""
    if valor_hora is None:
        return None
    return Decimal(minutos) / Decimal(60) * valor_hora * (Decimal(1) + recargo)


def _base_legal(regimen: str, tipo_dia: str) -> str:
    if regimen == REG_SUPLEMENTARIAS:
        return "CT art. 47 (8 h) y art. 55 num. 1-2 (50 % hasta 24:00; 100 % de 00:00 a 06:00)"
    if regimen == REG_EXTRAORDINARIAS:
        if tipo_dia in (TIPO_FERIADO_NACIONAL, TIPO_FERIADO_LOCAL, TIPO_TRASLADADO):
            return "CT art. 65 (descanso obligatorio) y art. 55 num. 4 (100 %)"
        return "CT art. 50 y art. 55 num. 4 (sábado/domingo: 100 %)"
    return ""


# ----------------------------------------------------------------------------
# Cálculo principal
# ----------------------------------------------------------------------------
def calcular_horas_extra(grid: pd.DataFrame, validacion: ResultadoValidacion, vigencias: dict,
                         p: ParametrosLegales = PARAMETROS) -> ResultadoHorasExtra:
    """
    `grid`: Grid con el calendario aplicado (columnas tipo_dia, incluir_calculo, origen_inclusion).
    `validacion`: la misma validación con la que se construyó el Grid.
    `vigencias`: remuneraciones.tabla_vigencias().
    """
    if "tipo_dia" not in grid:
        raise ValueError("El Grid debe construirse con el calendario antes de calcular horas extra.")

    nov = validacion.novedades
    ambiguas = set(zip(nov.loc[nov["tipo"] == NOV_MULTIPLE, COL_CODIGO], nov.loc[nov["tipo"] == NOV_MULTIPLE, "fecha"]))
    incons = set(zip(nov.loc[nov["tipo"] == NOV_INCONSISTENTE, COL_CODIGO],
                     nov.loc[nov["tipo"] == NOV_INCONSISTENTE, "fecha"]))

    filas = []
    con_marcas = grid[~grid["estado_dia"].isin([DIA_SIN_REGISTROS, DIA_DESCANSO])]
    for _, f in con_marcas.iterrows():
        jornada = (f[COL_CODIGO], f["fecha"])
        tipo = f["tipo_dia"]
        ajuste_manual = str(f.get("origen_inclusion", "")).startswith("Ajuste manual")
        alertas, motivo = [], ""

        # 1) ¿Qué régimen corresponde a este día?
        if f["incluir_calculo"]:
            regimen = REG_EXTRAORDINARIAS                # día de descanso incluido (o fecha incluida a mano)
        elif tipo == TIPO_LABORABLE and not ajuste_manual:
            regimen = REG_SUPLEMENTARIAS
        else:
            regimen = REG_EXCLUIDO
            motivo = (f"{f.get('origen_inclusion', '')}: excluido" if ajuste_manual
                      else f"«{tipo}» no está marcado para el cálculo (página Calendario)")

        # 2) ¿Se puede calcular? (marcaciones completas, sin ambigüedad ni inconsistencias)
        problemas = []
        if f["estado_dia"] != DIA_COMPLETO:
            problemas.append(f"Jornada {str(f['estado_dia']).lower()}")
        if jornada in ambiguas:
            problemas.append("más de una marcación válida para un mismo evento")
        if jornada in incons:
            problemas.append("horarios inconsistentes")
        tramos = []
        if not problemas:
            tramos = tramos_trabajados(f)
            if any(b <= a for a, b in tramos):
                problemas.append("un tramo termina antes de empezar (¿cruza la medianoche?)")

        if regimen == REG_EXCLUIDO:
            estado = EST_EXCLUIDO
        elif problemas:
            estado = EST_REVISION
            motivo = "; ".join(problemas).capitalize()
        else:
            estado = EST_CALCULADO

        # 3) Minutos
        trabajados = almuerzo = supl50 = supl100 = extra100 = nocturnos = None
        if tramos and not problemas:
            trabajados = sum(b - a for a, b in tramos)
            almuerzo = tramos[1][0] - tramos[0][1] if len(tramos) == 2 else 0
            nocturnos = minutos_nocturnos(tramos, p)
            if len(tramos) == 2 and almuerzo < p.descanso_minimo_min:
                alertas.append(f"Almuerzo de {almuerzo} min (art. 57: mínimo 30); se usa el tiempo real")
            if nocturnos:
                alertas.append(f"{nocturnos} min entre 19:00 y 06:00 (art. 49: revisar recargo nocturno)")
            if estado == EST_CALCULADO and regimen == REG_SUPLEMENTARIAS:
                supl50, supl100 = dividir_por_franja(exceso_sobre_jornada(tramos, p.jornada_maxima_min), p)
                extra100 = 0
                if supl50 + supl100 > p.limite_supl_dia_min:
                    alertas.append(f"{(supl50 + supl100) / 60:.2f} h suplementarias: supera 4 h diarias (art. 55)")
            elif estado == EST_CALCULADO and regimen == REG_EXTRAORDINARIAS:
                supl50, supl100, extra100 = 0, 0, trabajados

        # 4) Valores: primero exactos; luego el IMPORTE DIARIO de cada concepto se redondea a centavos
        remun = remuneracion_en(f[COL_CODIGO], f["fecha"], vigencias) if estado == EST_CALCULADO else None
        valor_hora = remun / Decimal(p.divisor_hora) if remun is not None else None
        e50 = e100 = ex = etotal = None              # exactos (sin redondear)
        v50 = v100 = vx = total = None               # redondeados a 2 decimales
        if estado == EST_CALCULADO:
            if remun is None:
                alertas.append("Sin remuneración registrada para esta fecha: no se calculan valores")
            else:
                e50 = valor(supl50, valor_hora, p.recargo_supl_diurno)
                e100 = valor(supl100, valor_hora, p.recargo_supl_madrugada)
                ex = valor(extra100, valor_hora, p.recargo_extraordinarias)
                etotal = e50 + e100 + ex
                v50, v100, vx = redondear(e50), redondear(e100), redondear(ex)   # ◄── redondeo diario
                total = v50 + v100 + vx              # suma de importes ya redondeados

        filas.append({
            COL_CODIGO: f[COL_CODIGO], COL_NOMBRE: f[COL_NOMBRE], "fecha": f["fecha"], "dia": f["dia"],
            "tipo_dia": tipo, "regimen": regimen, "estado": estado,
            "minutos_trabajados": trabajados, "minutos_almuerzo": almuerzo,
            "min_supl_50": supl50, "min_supl_100": supl100, "min_extra_100": extra100,
            "minutos_nocturnos": nocturnos,
            "remuneracion": remun, "valor_hora": valor_hora,
            "valor_supl_50_exacto": e50, "valor_supl_100_exacto": e100, "valor_extra_100_exacto": ex,
            "valor_total_exacto": etotal,
            "valor_supl_50": v50, "valor_supl_100": v100, "valor_extra_100": vx, "valor_total": total,
            "base_legal": _base_legal(regimen, tipo) if estado == EST_CALCULADO else "",
            "motivo": motivo, "alertas": alertas, "semaforo": SEMAFORO[estado],
        })

    dias = pd.DataFrame(filas, columns=COLUMNAS_DIAS)
    for col in ("minutos_trabajados", "minutos_almuerzo", "min_supl_50", "min_supl_100",
                "min_extra_100", "minutos_nocturnos"):
        dias[col] = dias[col].astype("Int64")
    if not dias.empty:
        dias = dias.sort_values(CLAVE_JORNADA).reset_index(drop=True)
        _alertar_limite_semanal(dias, p)
    dias["alertas"] = dias["alertas"].map(" | ".join)
    dias.loc[(dias["estado"] == EST_CALCULADO) & (dias["alertas"] != ""), "semaforo"] = "amarillo"

    return ResultadoHorasExtra(dias, p, _resumen(dias))


def _alertar_limite_semanal(dias: pd.DataFrame, p: ParametrosLegales) -> None:
    """Art. 55 num. 1: más de 12 h suplementarias en una semana (lunes a domingo) -> alerta en esos días."""
    calc = dias[dias["estado"] == EST_CALCULADO]
    semana = calc["fecha"].map(lambda f: f.isocalendar()[:2])          # (año ISO, n.º de semana)
    supl = (calc["min_supl_50"].fillna(0) + calc["min_supl_100"].fillna(0)).astype(int)
    totales = supl.groupby([calc[COL_CODIGO], semana]).transform("sum")
    for i in totales[totales > p.limite_supl_semana_min].index:
        if supl[i] > 0:
            dias.at[i, "alertas"] = dias.at[i, "alertas"] + [
                f"Semana con {totales[i] / 60:.2f} h suplementarias: supera 12 h (art. 55)"]


def _resumen(dias: pd.DataFrame) -> dict:
    calc = dias[dias["estado"] == EST_CALCULADO]

    def suma(col):
        return int(calc[col].fillna(0).sum())

    valores = calc["valor_total"].dropna()
    return {
        "jornadas": len(dias),
        "calculadas": len(calc),
        "revision": int((dias["estado"] == EST_REVISION).sum()),
        "excluidas": int((dias["estado"] == EST_EXCLUIDO).sum()),
        "min_supl_50": suma("min_supl_50"),
        "min_supl_100": suma("min_supl_100"),
        "min_extra_100": suma("min_extra_100"),
        "sin_remuneracion": int(calc["remuneracion"].isna().sum()),
        "valor_total": sum(valores, Decimal(0)) if len(valores) else None,
        "con_alertas": int((calc["alertas"] != "").sum()),
    }


def resumen_mensual(dias: pd.DataFrame) -> pd.DataFrame:
    """Totales por trabajador y mes (solo jornadas calculadas). Los valores siguen sin redondear."""
    calc = dias[dias["estado"] == EST_CALCULADO].copy()
    if calc.empty:
        return pd.DataFrame(columns=[COL_CODIGO, COL_NOMBRE, "anio", "mes", "jornadas", "min_supl_50",
                                     "min_supl_100", "min_extra_100", "valor_total", "dias_sin_remuneracion"])
    calc["anio"] = calc["fecha"].map(lambda f: f.year)
    calc["mes"] = calc["fecha"].map(lambda f: f.month)
    g = calc.groupby([COL_CODIGO, COL_NOMBRE, "anio", "mes"])
    return pd.DataFrame({
        "jornadas": g.size(),
        "min_supl_50": g["min_supl_50"].sum().astype(int),
        "min_supl_100": g["min_supl_100"].sum().astype(int),
        "min_extra_100": g["min_extra_100"].sum().astype(int),
        # sum() de Decimal con None: se suman solo los presentes; si falta alguno se avisa aparte
        "valor_total": g["valor_total"].apply(lambda s: sum(s.dropna(), Decimal(0)) if s.notna().any() else None),
        "dias_sin_remuneracion": g["remuneracion"].apply(lambda s: int(s.isna().sum())),
    }).reset_index()


def anexar_a_grid(grid: pd.DataFrame, dias: pd.DataFrame) -> pd.DataFrame:
    """
    Agrega al Grid (una fila por jornada) las columnas del cálculo legal, para mostrarlas juntas:
        minutos_trabajados, minutos_extra (suplementarias + extraordinarias), estado_legal,
        remuneracion y valor_dia (sin redondear).
    `merge(..., how="left")` conserva TODAS las filas del Grid; las jornadas sin cálculo
    (días sin marcaciones) quedan con esas columnas vacías.
    """
    d = dias[CLAVE_JORNADA + ["minutos_trabajados", "min_supl_50", "min_supl_100", "min_extra_100",
                              "estado", "remuneracion", "valor_total"]].copy()
    d["minutos_extra"] = (d["min_supl_50"] + d["min_supl_100"] + d["min_extra_100"]).astype("Int64")
    d = d.rename(columns={"estado": "estado_legal", "valor_total": "valor_dia"})
    d = d.drop(columns=["min_supl_50", "min_supl_100", "min_extra_100"])
    unido = grid.merge(d, on=CLAVE_JORNADA, how="left")
    if len(unido) != len(grid):          # red de seguridad: unir no puede duplicar jornadas
        raise RuntimeError("Al unir el cálculo legal, el Grid cambió de tamaño.")
    return unido
