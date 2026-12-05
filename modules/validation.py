"""
Validación (Etapa 6, parte 2).

Responsabilidad: revisar los registros ya limpiados y producir:
    - novedades:            una fila por cada cosa que merece atención (con su explicación)
    - dias:                 una fila por fecha, con su estado y sus observaciones
    - fechas_sin_registros: días laborables (lun-vie) del rango sin ninguna marcación
    - resumen:              contadores para tarjetas y para el Dashboard

Semáforo:  rojo = fallido · amarillo = advertencia · gris = información faltante
No inventa nada: solo describe lo que encuentra.
"""

from dataclasses import dataclass, field

import pandas as pd

from modules.config import REGLA_POR_EVENTO, TIPOS_REGISTRO
from modules.data_cleaner import (
    ESTADO_DESCONOCIDO,
    ESTADO_FALLIDO,
    ESTADO_NO_CLASIFICABLE,
    ESTADO_SIN_DEDO,
    ESTADO_VALIDO,
)

# --- Tipos de novedad ---
NOV_FALLIDA = "Marcación fallida"
NOV_DUPLICADA = "Marcación duplicada"
NOV_MULTIPLE = "Más de una marcación válida"
NOV_INCOMPLETA = "Jornada incompleta"
NOV_INCONSISTENTE = "Horario inconsistente"
NOV_NO_CLASIFICABLE = "Registro no clasificable"
NOV_DESCONOCIDO = "Resultado desconocido"
NOV_SIN_REGISTROS = "Fecha sin registros"

TIPOS_NOVEDAD = [
    NOV_FALLIDA, NOV_DUPLICADA, NOV_MULTIPLE, NOV_INCOMPLETA,
    NOV_INCONSISTENTE, NOV_NO_CLASIFICABLE, NOV_DESCONOCIDO, NOV_SIN_REGISTROS,
]

# --- Severidad (semáforo) ---
SEV_ROJO = "rojo"
SEV_AMARILLO = "amarillo"
SEV_GRIS = "gris"

# --- Estado de cada día ---
DIA_COMPLETO = "Completa"
DIA_INCOMPLETO = "Incompleta"
DIA_SIN_VALIDAS = "Sin marcaciones válidas"
DIA_SIN_REGISTROS = "Sin registros"

ORDEN_EVENTOS = list(TIPOS_REGISTRO.values())  # Ingreso, Salida almuerzo, Entrada almuerzo, Salida jornada
DIAS_SEMANA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

COLUMNAS_NOVEDADES = ["fecha", "dia", "tipo", "severidad", "detalle", "ids_registro"]


@dataclass
class ResultadoValidacion:
    novedades: pd.DataFrame
    dias: pd.DataFrame
    fechas_sin_registros: pd.DataFrame
    resumen: dict = field(default_factory=dict)

    @property
    def cuadra(self) -> bool:
        """True si cada registro quedó en exactamente una situación (no se perdió ninguno)."""
        return sum(self.resumen.get("situaciones", {}).values()) == self.resumen.get("total_registros", 0)


# ----------------------------------------------------------
# Ayudas pequeñas
# ----------------------------------------------------------
def _hhmm(hora) -> str:
    """Hora sin cero inicial, igual que en el PDF: 7:51, 12:08."""
    return f"{hora.hour}:{hora.minute:02d}"


def _dia(fecha) -> str:
    return DIAS_SEMANA[fecha.weekday()]


def _ids(valores) -> str:
    return ", ".join(str(int(v)) for v in valores)


def _anotar(lista: list, fecha, tipo: str, severidad: str, detalle: str, ids: str = "") -> None:
    lista.append({
        "fecha": fecha, "dia": _dia(fecha), "tipo": tipo,
        "severidad": severidad, "detalle": detalle, "ids_registro": str(ids),
    })


# ----------------------------------------------------------
# Validación
# ----------------------------------------------------------
def validar(registros: pd.DataFrame, reglas: dict | None = None) -> ResultadoValidacion:
    """`registros` debe venir de data_cleaner.limpiar()."""
    reglas = {**REGLA_POR_EVENTO, **(reglas or {})}
    nov: list = []

    # A) Novedades por registro ---------------------------------------------
    for r in registros.itertuples(index=False):
        base = f"{r.tipo_original} {_hhmm(r.hora)}"
        if r.estado in (ESTADO_FALLIDO, ESTADO_SIN_DEDO):
            _anotar(nov, r.fecha, NOV_FALLIDA, SEV_ROJO,
                    f"{base} ({r.resultado}, equipo {r.equipo})", r.id_registro)
        elif r.estado == ESTADO_NO_CLASIFICABLE:
            _anotar(nov, r.fecha, NOV_NO_CLASIFICABLE, SEV_AMARILLO,
                    f"{base} ({r.resultado}): no corresponde a las 4 marcaciones del Grid", r.id_registro)
        elif r.estado == ESTADO_DESCONOCIDO:
            _anotar(nov, r.fecha, NOV_DESCONOCIDO, SEV_AMARILLO,
                    f"{base}: resultado '{r.resultado}' no reconocido", r.id_registro)
        if r.duplicado:
            _anotar(nov, r.fecha, NOV_DUPLICADA, SEV_AMARILLO,
                    f"{base} ({r.resultado}): copia exacta del registro #{int(r.id_original)}", r.id_registro)

    # B) Más de una marcación válida para el mismo evento ------------------
    cand = registros[registros["es_candidato"]]
    for (fecha, evento), g in cand.groupby(["fecha", "evento"], sort=True):
        if len(g) < 2:
            continue
        g = g.sort_values(["fecha_hora", "id_registro"])
        horas = ", ".join(_hhmm(h) for h in g["hora"])
        elegida = g[g["seleccionada"]]
        if elegida.empty:
            continue
        e = elegida.iloc[0]
        nombre_regla = "primera" if reglas[e.tipo_original] == "primera" else "última"
        _anotar(nov, fecha, NOV_MULTIPLE, SEV_AMARILLO,
                f"{evento}: {len(g)} marcaciones válidas ({horas}). Según la regla se conserva la {nombre_regla} ({_hhmm(e.hora)})",
                _ids(g["id_registro"]))

    # C) Por jornada: incompleta e inconsistente ----------------------------
    filas_dias = []
    for fecha, g in registros.groupby("fecha", sort=True):
        elegidas = g[g["seleccionada"]].set_index("evento")["hora"]
        presentes = [e for e in ORDEN_EVENTOS if e in elegidas.index]
        faltan = [e for e in ORDEN_EVENTOS if e not in elegidas.index]
        ids_dia = _ids(g["id_registro"])

        if faltan:
            detalle = "Ninguna marcación válida" if not presentes else "Faltan: " + ", ".join(faltan)
            _anotar(nov, fecha, NOV_INCOMPLETA, SEV_GRIS, detalle, ids_dia)

        for anterior, siguiente in zip(presentes, presentes[1:]):
            if elegidas[siguiente] < elegidas[anterior]:
                _anotar(nov, fecha, NOV_INCONSISTENTE, SEV_AMARILLO,
                        f"{siguiente} ({_hhmm(elegidas[siguiente])}) es anterior a {anterior} ({_hhmm(elegidas[anterior])})",
                        ids_dia)

        if not presentes:
            estado_dia = DIA_SIN_VALIDAS
        elif faltan:
            estado_dia = DIA_INCOMPLETO
        else:
            estado_dia = DIA_COMPLETO
        filas_dias.append({
            "fecha": fecha, "dia": _dia(fecha), "n_registros": len(g),
            "n_fallidas": int(g["estado"].isin([ESTADO_FALLIDO, ESTADO_SIN_DEDO]).sum()),
            "n_duplicadas": int(g["duplicado"].sum()),
            "marcaciones_en_grid": len(presentes),
            "estado_dia": estado_dia,
        })

    # D) Fechas sin registros (solo días laborables lun-vie del rango) ------
    sin_registros = []
    if not registros.empty:
        con_registros = set(registros["fecha"])
        for d in pd.bdate_range(registros["fecha"].min(), registros["fecha"].max()):
            if d.date() not in con_registros:
                sin_registros.append(d.date())
    for fecha in sin_registros:
        _anotar(nov, fecha, NOV_SIN_REGISTROS, SEV_GRIS,
                "Día laborable sin marcaciones (puede ser feriado, permiso o vacaciones)")
        filas_dias.append({
            "fecha": fecha, "dia": _dia(fecha), "n_registros": 0, "n_fallidas": 0,
            "n_duplicadas": 0, "marcaciones_en_grid": 0, "estado_dia": DIA_SIN_REGISTROS,
        })

    # E) Armar las tablas ---------------------------------------------------
    novedades = pd.DataFrame(nov, columns=COLUMNAS_NOVEDADES)
    if not novedades.empty:
        novedades = novedades.sort_values("fecha", kind="stable").reset_index(drop=True)

    dias = pd.DataFrame(filas_dias, columns=[
        "fecha", "dia", "n_registros", "n_fallidas", "n_duplicadas",
        "marcaciones_en_grid", "estado_dia"])
    if not dias.empty:
        dias = dias.sort_values("fecha").reset_index(drop=True)
    texto_por_fecha: dict = {}
    for n in nov:
        texto_por_fecha.setdefault(n["fecha"], []).append(f'{n["tipo"]}: {n["detalle"]}')
    dias["observaciones"] = dias["fecha"].map(lambda f: " | ".join(texto_por_fecha.get(f, [])))
    # Semáforo del día: gris = falta información; amarillo = completa pero con novedades; verde = limpia
    dias["semaforo"] = [
        "gris" if estado != DIA_COMPLETO else ("amarillo" if obs else "verde")
        for estado, obs in zip(dias["estado_dia"], dias["observaciones"])
    ]

    sin_reg_df = pd.DataFrame(
        [{"fecha": f, "dia": _dia(f)} for f in sin_registros], columns=["fecha", "dia"])

    # F) Resumen ------------------------------------------------------------
    def contar(tipo):
        return sum(1 for n in nov if n["tipo"] == tipo)

    def dias_con(tipo):
        return len({n["fecha"] for n in nov if n["tipo"] == tipo})

    estado = registros["estado"]
    resumen = {
        "total_registros": len(registros),
        "dias_con_registros": int(registros["fecha"].nunique()) if not registros.empty else 0,
        "validas": int((estado == ESTADO_VALIDO).sum()),
        "fallidas": int((estado == ESTADO_FALLIDO).sum()),
        "sin_dedo": int((estado == ESTADO_SIN_DEDO).sum()),
        "desconocidas": int((estado == ESTADO_DESCONOCIDO).sum()),
        "no_clasificables": int((estado == ESTADO_NO_CLASIFICABLE).sum()),
        "duplicadas": int(registros["duplicado"].sum()),
        "en_grid": int(registros["seleccionada"].sum()),
        "validas_no_elegidas": int((registros["es_candidato"] & ~registros["seleccionada"]).sum()),
        "dias_completos": int((dias["estado_dia"] == DIA_COMPLETO).sum()),
        "dias_incompletos": int(dias["estado_dia"].isin([DIA_INCOMPLETO, DIA_SIN_VALIDAS]).sum()),
        "dias_sin_validas": int((dias["estado_dia"] == DIA_SIN_VALIDAS).sum()),
        "fechas_sin_registros": len(sin_registros),
        "dias_multiples_validas": dias_con(NOV_MULTIPLE),
        "dias_inconsistentes": dias_con(NOV_INCONSISTENTE),
        "situaciones": registros["situacion"].value_counts().to_dict(),
        "novedades_por_tipo": {t: contar(t) for t in TIPOS_NOVEDAD},
    }
    return ResultadoValidacion(novedades, dias, sin_reg_df, resumen)