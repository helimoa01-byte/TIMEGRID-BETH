"""
Calendario laboral: fines de semana, feriados de Ecuador, traslados y suspensiones.

Responsabilidad:
    1. Leer y guardar el calendario (datos/calendario_ecuador.csv), editable por el usuario.
    2. Decir qué TIPO de día es cada fecha (laborable, sábado, feriado nacional, trasladado...).
    3. Decidir si una jornada cuenta para el cálculo de horas extraordinarias, según los tipos
       de día que elija el usuario y los ajustes manuales (datos/ajustes_calculo.csv).

Este módulo NO calcula horas ni porcentajes legales (eso lo hace horas_extra.py): solo clasifica días.

Conceptos del calendario (columnas del CSV):
    fecha            día en que efectivamente se descansa
    fecha_original   día de la conmemoración. Si es distinta de `fecha`, el feriado fue
                     TRASLADADO (p. ej., 1 de mayo de 2024 miércoles -> se descansa el viernes 3).
                     Ese 1 de mayo pasa a ser un día laborable normal.
    categoria        Feriado nacional | Feriado local | Suspensión por decreto
    recuperable      si/no. Una suspensión recuperable se compensa con horas en otros días:
                     NO es un día de descanso obligatorio como un feriado.
    activo           si/no. Solo las filas activas se aplican. Los feriados cantonales vienen
                     desactivados: dependen del cantón donde trabaja la persona.
    estado           verificado | por confirmar
    fuente           de dónde se tomó el dato
"""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from modules.config import COL_CODIGO

CARPETA_DATOS = Path(__file__).resolve().parent.parent / "datos"
RUTA_CALENDARIO = CARPETA_DATOS / "calendario_ecuador.csv"
RUTA_AJUSTES = CARPETA_DATOS / "ajustes_calculo.csv"

COLUMNAS_CALENDARIO = ["fecha", "fecha_original", "nombre", "categoria", "ambito",
                       "recuperable", "activo", "estado", "fuente"]
COLUMNAS_AJUSTES = ["fecha", COL_CODIGO, "incluir", "motivo"]

CAT_NACIONAL = "Feriado nacional"
CAT_LOCAL = "Feriado local"
CAT_DECRETO = "Suspensión por decreto"
CATEGORIAS = [CAT_NACIONAL, CAT_LOCAL, CAT_DECRETO]

# --- Tipos de día (cada fecha tiene exactamente UNO) ---
TIPO_LABORABLE = "Laborable"
TIPO_SABADO = "Sábado"
TIPO_DOMINGO = "Domingo"
TIPO_FERIADO_NACIONAL = "Feriado nacional"
TIPO_FERIADO_LOCAL = "Feriado local"
TIPO_TRASLADADO = "Día trasladado oficialmente"
TIPO_DECRETO = "Suspensión por decreto (no recuperable)"
TIPO_DECRETO_RECUPERABLE = "Suspensión recuperable"
TIPOS_DIA = [TIPO_LABORABLE, TIPO_SABADO, TIPO_DOMINGO, TIPO_FERIADO_NACIONAL, TIPO_FERIADO_LOCAL,
             TIPO_TRASLADADO, TIPO_DECRETO, TIPO_DECRETO_RECUPERABLE]

# Tipos que el usuario puede elegir para el cálculo de horas extraordinarias (todos menos laborable).
TIPOS_SELECCIONABLES = TIPOS_DIA[1:]
# Por defecto: los días de descanso. La suspensión recuperable NO, porque ese tiempo se compensa.
# Es solo un punto de partida editable; la regla legal se aplica en horas_extra.py.
TIPOS_POR_DEFECTO = [t for t in TIPOS_SELECCIONABLES if t != TIPO_DECRETO_RECUPERABLE]

# Prioridad si dos filas activas caen el mismo día: gana la de número menor
_PRIORIDAD = {CAT_NACIONAL: 0, CAT_LOCAL: 1, CAT_DECRETO: 2}
_SI = {"si", "sí", "s", "true", "1", "x"}


def _a_bool(valor) -> bool:
    return str(valor).strip().lower() in _SI


def _a_fecha(valor):
    """'2024-05-03' -> date(2024, 5, 3). Texto vacío o inválido -> None."""
    f = pd.to_datetime(str(valor).strip(), errors="coerce", format="%Y-%m-%d")
    return None if pd.isna(f) else f.date()


@dataclass
class Calendario:
    """Calendario ya leído y revisado."""
    tabla: pd.DataFrame          # todas las filas, con fecha y fecha_original como date
    errores: list[str]           # filas con problemas (no se aplican)

    @property
    def activos(self) -> pd.DataFrame:
        return self.tabla[self.tabla["activo"]]

    def por_fecha(self) -> dict:
        """{fecha: fila} solo de filas activas. Si hay dos el mismo día, gana la de mayor prioridad."""
        act = self.activos.assign(_p=self.activos["categoria"].map(_PRIORIDAD))
        act = act.sort_values(["fecha", "_p"])
        return {f: fila for f, fila in act.drop_duplicates("fecha").set_index("fecha").iterrows()}

    def fechas_originales_trasladadas(self) -> dict:
        """{fecha original: texto} de los feriados activos que se movieron a otro día."""
        mov = self.activos[self.activos["fecha"] != self.activos["fecha_original"]]
        return {o: f"Fecha original de «{n}» (se descansa el {f:%d/%m/%Y}); es día laborable"
                for o, n, f in zip(mov["fecha_original"], mov["nombre"], mov["fecha"])}


def cargar_calendario(ruta: Path = RUTA_CALENDARIO) -> Calendario:
    """Lee el CSV. Las filas con fecha o categoría inválidas se informan en `errores` y no se aplican."""
    if not ruta.exists():
        return Calendario(pd.DataFrame(columns=COLUMNAS_CALENDARIO + ["activo"]),
                          [f"No existe el archivo {ruta.name}."])
    crudo = pd.read_csv(ruta, dtype=str, keep_default_na=False, encoding="utf-8")
    return revisar_calendario(crudo)


def revisar_calendario(crudo: pd.DataFrame) -> Calendario:
    """Convierte textos a fechas/booleanos y separa las filas inválidas (sirve también para el editor)."""
    t = crudo.reindex(columns=COLUMNAS_CALENDARIO, fill_value="").fillna("").astype(str).copy()
    errores = []
    t["fecha"] = t["fecha"].map(_a_fecha)
    t["fecha_original"] = [_a_fecha(o) or f for o, f in zip(t["fecha_original"], t["fecha"])]
    for i, fila in t.iterrows():
        if fila["fecha"] is None:
            errores.append(f"Fila {i + 2}: fecha inválida (use AAAA-MM-DD). «{fila['nombre']}»")
        elif fila["categoria"] not in CATEGORIAS:
            errores.append(f"Fila {i + 2}: categoría «{fila['categoria']}» no válida "
                           f"(use: {', '.join(CATEGORIAS)}).")
    validas = t["fecha"].notna() & t["categoria"].isin(CATEGORIAS)
    t = t[validas].copy()
    t["recuperable"] = t["recuperable"].map(_a_bool)
    t["activo"] = t["activo"].map(_a_bool)
    return Calendario(t.sort_values("fecha").reset_index(drop=True), errores)


def guardar_calendario(tabla: pd.DataFrame, ruta: Path = RUTA_CALENDARIO) -> None:
    """Escribe el calendario como texto (si/no, AAAA-MM-DD) para que se pueda abrir con Excel."""
    salida = tabla.reindex(columns=COLUMNAS_CALENDARIO).copy()
    for col in ("fecha", "fecha_original"):
        salida[col] = salida[col].map(lambda f: f.isoformat() if isinstance(f, date) else str(f or ""))
    for col in ("recuperable", "activo"):
        salida[col] = salida[col].map(lambda v: "si" if (v is True or _a_bool(v)) else "no")
    ruta.parent.mkdir(parents=True, exist_ok=True)
    salida.to_csv(ruta, index=False, encoding="utf-8")


def tipo_de_dia(fecha: date, especiales: dict) -> tuple[str, str]:
    """
    (tipo, nombre del día especial) de UNA fecha. `especiales` = Calendario.por_fecha().
    Un feriado o suspensión activo tiene prioridad sobre el fin de semana.
    """
    fila = especiales.get(fecha)
    if fila is not None:
        if fila["categoria"] == CAT_DECRETO:
            tipo = TIPO_DECRETO_RECUPERABLE if fila["recuperable"] else TIPO_DECRETO
        elif fila["fecha_original"] != fecha:
            tipo = TIPO_TRASLADADO
        else:
            tipo = TIPO_FERIADO_NACIONAL if fila["categoria"] == CAT_NACIONAL else TIPO_FERIADO_LOCAL
        return tipo, f"{fila['nombre']} ({fila['ambito']})"
    if fecha.weekday() == 5:
        return TIPO_SABADO, ""
    if fecha.weekday() == 6:
        return TIPO_DOMINGO, ""
    return TIPO_LABORABLE, ""


def es_descanso(tipo: str) -> bool:
    """¿Es un día en que normalmente NO se trabaja? (todo menos laborable)."""
    return tipo != TIPO_LABORABLE


def dias_descanso(calendario: Calendario) -> dict:
    """{fecha: nombre} de los días especiales activos (para validation.py). Los fines de
    semana no se listan: validation.py los reconoce por el día de la semana."""
    return {f: f"{fila['nombre']}" for f, fila in calendario.por_fecha().items()}


# ----------------------------------------------------------------------------
# Ajustes manuales: incluir o excluir una fecha concreta del cálculo
# ----------------------------------------------------------------------------
def cargar_ajustes(ruta: Path = RUTA_AJUSTES) -> pd.DataFrame:
    """fecha (date), codigo_empleado (vacío = todos), incluir (bool), motivo."""
    if not ruta.exists():
        return pd.DataFrame({"fecha": pd.Series(dtype=object), COL_CODIGO: pd.Series(dtype=str),
                             "incluir": pd.Series(dtype=bool), "motivo": pd.Series(dtype=str)})
    a = pd.read_csv(ruta, dtype=str, keep_default_na=False, encoding="utf-8")
    a = a.reindex(columns=COLUMNAS_AJUSTES, fill_value="")
    a["fecha"] = a["fecha"].map(_a_fecha)
    a["incluir"] = a["incluir"].map(_a_bool)
    a[COL_CODIGO] = a[COL_CODIGO].str.strip()
    return a[a["fecha"].notna()].reset_index(drop=True)


def guardar_ajustes(ajustes: pd.DataFrame, ruta: Path = RUTA_AJUSTES) -> None:
    salida = ajustes.reindex(columns=COLUMNAS_AJUSTES).copy()
    salida = salida[salida["fecha"].notna() & (salida["fecha"].astype(str).str.strip() != "")]
    salida["fecha"] = salida["fecha"].map(lambda f: f.isoformat() if isinstance(f, date) else str(f))
    salida["incluir"] = salida["incluir"].map(lambda v: "si" if (v is True or _a_bool(v)) else "no")
    salida[COL_CODIGO] = salida[COL_CODIGO].fillna("").astype(str)
    salida["motivo"] = salida["motivo"].fillna("").astype(str)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    salida.to_csv(ruta, index=False, encoding="utf-8")


def anotar_jornadas(tabla: pd.DataFrame, calendario: Calendario, tipos_incluidos: list[str],
                    ajustes: pd.DataFrame | None = None) -> pd.DataFrame:
    """
    Añade a una tabla con columnas (codigo_empleado, fecha) — el Grid, por ejemplo — las columnas:
        tipo_dia           Laborable, Sábado, Feriado nacional, ...
        dia_especial       nombre del feriado o decreto ("" si no hay)
        nota_calendario    p. ej., "Fecha original de «Día del Trabajo» ...; es día laborable"
        incluir_calculo    True si la jornada cuenta para horas extraordinarias
        origen_inclusion   por qué: "Tipo de día" o "Ajuste manual: <motivo>"
    Regla: cuenta si su tipo está en `tipos_incluidos`, salvo que un ajuste manual diga otra cosa.
    Un ajuste con código vacío vale para todos los trabajadores; uno con código, solo para esa
    persona (y gana sobre el general).
    """
    t = tabla.copy()
    especiales = calendario.por_fecha()
    originales = calendario.fechas_originales_trasladadas()
    tipos = [tipo_de_dia(f, especiales) for f in t["fecha"]]
    t["tipo_dia"] = [tp for tp, _ in tipos]
    t["dia_especial"] = [n for _, n in tipos]
    t["nota_calendario"] = [originales.get(f, "") for f in t["fecha"]]
    t["incluir_calculo"] = t["tipo_dia"].isin(tipos_incluidos)
    t["origen_inclusion"] = "Tipo de día"

    if ajustes is not None and not ajustes.empty:
        generales = {f: (inc, m) for f, c, inc, m in ajustes[COLUMNAS_AJUSTES].itertuples(index=False) if not c}
        personales = {(c, f): (inc, m) for f, c, inc, m in ajustes[COLUMNAS_AJUSTES].itertuples(index=False) if c}
        incl, orig = [], []
        for c, f, i, o in zip(t[COL_CODIGO], t["fecha"], t["incluir_calculo"], t["origen_inclusion"]):
            ajuste = personales.get((c, f)) or generales.get(f)
            if ajuste:
                incl.append(bool(ajuste[0]))
                orig.append(f"Ajuste manual: {ajuste[1]}" if ajuste[1] else "Ajuste manual")
            else:
                incl.append(i)
                orig.append(o)
        t["incluir_calculo"], t["origen_inclusion"] = incl, orig
    return t


def calendario_periodo(desde: date, hasta: date, calendario: Calendario) -> pd.DataFrame:
    """Una fila por fecha del rango, con su tipo y nombre: para revisar el calendario en pantalla."""
    especiales = calendario.por_fecha()
    originales = calendario.fechas_originales_trasladadas()
    filas = []
    for d in pd.date_range(desde, hasta):
        f = d.date()
        tipo, nombre = tipo_de_dia(f, especiales)
        filas.append({"fecha": f, "tipo_dia": tipo, "dia_especial": nombre,
                      "nota_calendario": originales.get(f, "")})
    return pd.DataFrame(filas)
