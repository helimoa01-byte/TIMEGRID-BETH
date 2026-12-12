"""
Exportación a Excel.

Responsabilidad: tomar los resultados ya calculados y escribirlos en un libro .xlsx con seis hojas.
No calcula nada nuevo y no usa Streamlit: recibe datos y devuelve los bytes del archivo.

Hojas:
    1. GRID GENERAL            una fila por fecha con las cuatro marcaciones
    2. MARCACIONES ORIGINALES  todos los registros extraídos del PDF (ninguno se omite)
    3. DUPLICADOS              copias exactas de otro registro
    4. MARCACIONES FALLIDAS    registros con resultado «Fallido» o «No puso Ded»
    5. HORAS ADICIONALES       tiempo posterior a las 16:30 por jornada y acumulado
    6. OBSERVACIONES           jornadas incompletas y demás novedades
    7. HORAS EXTRA (LEGAL)     cálculo legal por jornada: importes del día redondeados a 2 decimales
    8. LIQUIDACIÓN MENSUAL     por trabajador y mes: suma de los importes diarios redondeados

Todas las tablas empiezan con Trabajador e Identificación, y las columnas se
buscan por su NOMBRE (no por su letra), así agregar una columna no descoloca fórmulas ni anchos.
Las hojas 7 y 8 solo se agregan si se entrega el cálculo legal.

Cada hoja empieza con una franja de presentación (logotipo + nombre del programa + datos del archivo)
y la tabla comienza más abajo, en FILA_ENCABEZADO.
Una celda vacía significa "no hay dato": nunca se escribe una hora que no esté en el PDF.
"""

from datetime import datetime
from decimal import Decimal
from io import BytesIO

import pandas as pd
from openpyxl import Workbook
from openpyxl.drawing.image import Image as ImagenExcel
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from modules.config import (
    COL_CODIGO, COL_NOMBRE, COLOR_SEVERIDAD, COLORES, LOGO_EXCEL, NOMBRE_APP, SUBTITULO, TIPOS_REGISTRO,
)
from modules.data_cleaner import ESTADO_FALLIDO, ESTADO_SIN_DEDO
from modules.grid_builder import COLUMNA_ID, EVENTOS

# Cómo se pinta cada situación de un registro (el mismo criterio de las tablas de la aplicación)
SEVERIDAD_SITUACION = {
    "En el Grid": "verde",
    "Válida no elegida": "amarillo",
    "Duplicado": "amarillo",
    "No válida": "rojo",
    "No clasificable": "amarillo",
}

FORMATO_FECHA = "dd/mm/yyyy"
FORMATO_HORA = "hh:mm"
FORMATO_DURACION = "[h]:mm"          # los corchetes permiten pasar de 24 horas en un acumulado
FORMATO_HORAS = "0.00"               # horas en decimal: 2.25 = 2 h 15 min
FORMATO_USD = "#,##0.00"             # valores YA redondeados a centavos
FORMATO_USD_EXACTO = "#,##0.0000"    # valores sin redondear (se muestran 4 decimales; se guarda todo)

ANCHO_MINIMO, ANCHO_MAXIMO = 10, 60

# Distribución vertical de cada hoja:  filas 1-4 = franja con el logotipo · fila 5 = espacio ·
# fila 6 = encabezado de la tabla · fila 7 en adelante = datos.
FILA_ENCABEZADO = 6
ALTO_FILA_FRANJA = 20          # puntos de alto de cada una de las 4 filas de la franja
ALTO_LOGO_PX = 96              # alto del logotipo en la hoja; el ancho se calcula solo (no se deforma)

_LADO = Side(style="thin", color="D9D9E0")                 # línea fina gris claro
BORDE = Border(left=_LADO, right=_LADO, top=_LADO, bottom=_LADO)


# ----------------------------------------------------------
# Ayudas de escritura
# ----------------------------------------------------------
def _valor(v):
    """Convierte lo que da pandas en algo que Excel entiende. Vacío (NaN, NA, None) -> celda vacía."""
    if v is None or (not isinstance(v, (list, tuple, dict)) and pd.isna(v)):
        return None
    if hasattr(v, "item") and not isinstance(v, (pd.Timestamp, pd.Timedelta)):
        return v.item()                      # entero o booleano de numpy -> de Python
    return v


def _relleno(severidad: str | None):
    color = COLOR_SEVERIDAD.get(severidad) if severidad else None
    return PatternFill("solid", fgColor=color.lstrip("#")) if color else None


def _franja(ws, nombre_hoja: str, origen: str, n_columnas: int) -> None:
    """
    Franja de presentación de la hoja (filas 1 a 5): fondo lavanda, logotipo a la izquierda y,
    a su derecha, el nombre del programa, el nombre de la hoja y los datos del archivo.
    Si el archivo del logotipo no existe, la franja se dibuja igual, sin imagen.
    """
    relleno = PatternFill("solid", fgColor=COLORES["lavanda_claro"].lstrip("#"))
    for fila in range(1, 5):
        ws.row_dimensions[fila].height = ALTO_FILA_FRANJA
        for col in range(1, max(n_columnas, 8) + 1):
            ws.cell(row=fila, column=col).fill = relleno
    ws.row_dimensions[FILA_ENCABEZADO - 1].height = 6          # fila 5: pequeño respiro antes de la tabla

    morado = COLORES["morado_oscuro"].lstrip("#")
    ws["C1"] = NOMBRE_APP
    ws["C1"].font = Font(bold=True, size=20, color=morado)
    ws["C2"] = SUBTITULO
    ws["C2"].font = Font(italic=True, size=10, color="7A6E8C")
    ws["C3"] = nombre_hoja
    ws["C3"].font = Font(bold=True, size=12, color=morado)
    ws["C4"] = origen
    ws["C4"].font = Font(size=9, color="7A6E8C")

    if LOGO_EXCEL.exists():
        logo = ImagenExcel(str(LOGO_EXCEL))
        proporcion = logo.width / logo.height
        logo.height = ALTO_LOGO_PX                              # se fija el alto y el ancho se deduce:
        logo.width = round(ALTO_LOGO_PX * proporcion)           # así la imagen conserva su forma
        ws.add_image(logo, "A1")


def _escribir_hoja(wb: Workbook, titulo: str, tabla: pd.DataFrame, formatos: dict | None = None,
                   severidades: list | None = None, vacia: str = "", origen: str = "") -> tuple:
    """
    Escribe `tabla` en una hoja nueva: franja con logotipo, encabezado con color, filtros, filas fijas,
    anchos ajustados y cada fila pintada según su severidad (verde/amarillo/rojo/gris).
    Devuelve (hoja, número de la última fila de datos).
    """
    formatos = formatos or {}
    ws = wb.create_sheet(titulo)
    columnas = list(tabla.columns)

    _franja(ws, titulo.title(), origen, len(columnas))

    for j, nombre in enumerate(columnas, start=1):
        ws.cell(row=FILA_ENCABEZADO, column=j, value=nombre)
    for i, fila in enumerate(tabla.itertuples(index=False), start=1):
        for j, v in enumerate(fila, start=1):
            ws.cell(row=FILA_ENCABEZADO + i, column=j, value=_valor(v))
    ultima = FILA_ENCABEZADO + len(tabla)                      # última fila con datos (o el encabezado si no hay)

    # Encabezado
    for celda in ws[FILA_ENCABEZADO]:
        celda.fill = PatternFill("solid", fgColor=COLORES["morado_oscuro"].lstrip("#"))
        celda.font = Font(bold=True, color="FFFFFF")
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        celda.border = BORDE
    ws.row_dimensions[FILA_ENCABEZADO].height = 32

    # Datos: formato de cada columna, color de la fila y bordes
    for i, fila in enumerate(ws.iter_rows(min_row=FILA_ENCABEZADO + 1, max_row=ultima), start=0):
        relleno = _relleno(severidades[i]) if severidades is not None and len(tabla) else None
        for celda, nombre in zip(fila, columnas):
            celda.border = BORDE
            es_texto_largo = formatos.get(nombre) == "texto"
            es_fecha_u_hora = formatos.get(nombre) in (FORMATO_FECHA, FORMATO_HORA, FORMATO_DURACION)
            celda.alignment = Alignment(
                vertical="top", wrap_text=es_texto_largo,
                horizontal="center" if es_fecha_u_hora else None,
            )
            if nombre in formatos and formatos[nombre] != "texto":
                celda.number_format = formatos[nombre]
            if relleno:
                celda.fill = relleno

    # Anchos: según el contenido más largo de cada columna (con tope)
    for j, nombre in enumerate(columnas, start=1):
        largo = max([len(str(nombre))] + [_largo(_valor(v)) for v in tabla[nombre] if _valor(v) is not None])
        ws.column_dimensions[get_column_letter(j)].width = max(ANCHO_MINIMO, min(ANCHO_MAXIMO, largo + 3))

    ws.freeze_panes = f"A{FILA_ENCABEZADO + 1}"
    ws.auto_filter.ref = f"A{FILA_ENCABEZADO}:{get_column_letter(len(columnas))}{ultima}"

    if tabla.empty and vacia:
        ws.cell(row=FILA_ENCABEZADO + 1, column=1, value=vacia).font = Font(italic=True, color="65458A")
    return ws, ultima


def _largo(v) -> int:
    """Caracteres que ocupa un valor en pantalla (un Decimal exacto tiene 28 dígitos, pero se ve con 4)."""
    if isinstance(v, (Decimal, float)):
        return len(f"{v:,.4f}")
    return len(str(v))


def _letra(tabla: pd.DataFrame, nombre: str) -> str:
    """Letra de Excel de una columna, buscada por su nombre:  'Observaciones' -> 'L'."""
    return get_column_letter(list(tabla.columns).index(nombre) + 1)


def _trabajador(df: pd.DataFrame) -> dict:
    """Las dos primeras columnas de cada tabla: quién es el trabajador."""
    return {"Trabajador": df[COL_NOMBRE].to_numpy(), "Identificación": df[COL_CODIGO].to_numpy()}


def _horas(minutos):
    """Minutos -> horas decimales para Excel (vacío si no hay cálculo)."""
    return None if minutos is None or pd.isna(minutos) else int(minutos) / 60


def _nota(ws, fila: int, texto: str, negrita: bool = False) -> None:
    celda = ws.cell(row=fila, column=1, value=texto)
    celda.font = Font(italic=not negrita, bold=negrita, color="65458A")


def _texto_reglas(reglas: dict) -> str:
    nombre = {"primera": "primera", "ultima": "última"}
    partes = [f"{TIPOS_REGISTRO[tipo]}: {nombre[reglas[tipo]]}" for tipo in TIPOS_REGISTRO]
    return "Regla aplicada cuando hay varias marcaciones válidas para un mismo evento — " + "; ".join(partes) + "."


# ----------------------------------------------------------
# Preparación de cada tabla (qué columnas y qué filas lleva cada hoja)
# ----------------------------------------------------------
def _tabla_grid(grid: pd.DataFrame) -> pd.DataFrame:
    t = pd.DataFrame({**_trabajador(grid), "Fecha": grid["fecha"].to_numpy(),
                      "Día": grid["dia"].str.capitalize().to_numpy()})
    if "tipo_dia" in grid:
        t["Tipo de día"] = grid["tipo_dia"].to_numpy()
    for evento in EVENTOS:
        t[evento] = grid[evento].to_numpy()
    if "minutos_trabajados" in grid:                         # resultado del cálculo legal
        t["Horas trabajadas"] = grid["minutos_trabajados"].map(_horas).to_numpy()
        t["Horas extra (legal)"] = grid["minutos_extra"].map(_horas).to_numpy()
    t["Estado de la jornada"] = grid["estado_dia"].to_numpy()
    t["Observaciones"] = grid["observaciones"].to_numpy()
    if "minutos_trabajados" in grid:
        t["Remuneración (USD)"] = grid["remuneracion"].to_numpy()
        t["Valor del día (USD)"] = grid["valor_dia"].to_numpy()
        t["Cálculo legal"] = grid["estado_legal"].to_numpy()
    for evento in EVENTOS:                                   # trazabilidad: de qué registro viene cada hora
        t[f"ID {evento}"] = grid[COLUMNA_ID[evento]].to_numpy()
    return t


def _tabla_originales(registros: pd.DataFrame) -> pd.DataFrame:
    r = registros.sort_values("id_registro")
    return pd.DataFrame({
        "ID": r["id_registro"], **_trabajador(r), "Archivo": r.get("archivo", ""), "Fecha": r["fecha"], "Hora": r["hora"], "Equipo": r["equipo"],
        "Tipo de registro": r["tipo_original"], "Resultado": r["resultado"], "Estado": r["estado"],
        "Situación": r["situacion"], "Copia exacta del ID": r["id_original"],
        "Página": r["pagina"], "Línea": r["linea"], "Texto original": r["texto_original"],
    })


def _tabla_duplicados(registros: pd.DataFrame) -> pd.DataFrame:
    r = registros[registros["duplicado"]].sort_values("id_registro")
    return pd.DataFrame({
        "ID": r["id_registro"], **_trabajador(r), "Fecha": r["fecha"], "Hora": r["hora"], "Equipo": r["equipo"],
        "Tipo de registro": r["tipo_original"], "Resultado": r["resultado"],
        "Copia exacta del ID": r["id_original"], "Página": r["pagina"], "Línea": r["linea"],
    })


def _tabla_fallidas(registros: pd.DataFrame) -> pd.DataFrame:
    r = registros[registros["estado"].isin([ESTADO_FALLIDO, ESTADO_SIN_DEDO])].sort_values("id_registro")
    return pd.DataFrame({
        "ID": r["id_registro"], **_trabajador(r), "Fecha": r["fecha"], "Hora": r["hora"], "Equipo": r["equipo"],
        "Tipo de registro": r["tipo_original"], "Resultado": r["resultado"],
        "Situación": r["situacion"], "Página": r["pagina"], "Línea": r["linea"],
    })


def _tabla_horas(horas) -> pd.DataFrame:
    d = horas.dias
    por_dia = 1440.0                                         # minutos que tiene un día: Excel guarda las duraciones en días
    return pd.DataFrame({
        **_trabajador(d),
        "Fecha": d["fecha"], "Día": d["dia"].str.capitalize(), "Salida de la jornada": d["salida_jornada"],
        "Estado del cálculo": d["estado_calculo"],
        "Tiempo posterior (definitivo)": d["minutos_definitivos"].map(lambda m: None if pd.isna(m) else m / por_dia),
        "Referencial (no se suma)": d["minutos_referenciales"].map(lambda m: None if pd.isna(m) else m / por_dia),
        "Acumulado definitivo": d["acumulado_minutos"].map(lambda m: None if pd.isna(m) else m / por_dia),
        "Motivo": d["motivo"], "ID de la salida": d["id_salida_jornada"],
    })


def _tabla_observaciones(val) -> pd.DataFrame:
    n = val.novedades
    return pd.DataFrame({
        **_trabajador(n),
        "Fecha": n["fecha"], "Día": n["dia"].str.capitalize(), "Tipo de novedad": n["tipo"],
        "Severidad": n["severidad"].str.capitalize(), "Detalle": n["detalle"],
        "IDs de los registros": n["ids_registro"],
    })


def _tabla_horas_extra(dias: pd.DataFrame) -> pd.DataFrame:
    """Cálculo legal por jornada (horas en decimal con sus minutos; importes redondeados por día)."""
    return pd.DataFrame({
        **_trabajador(dias), "Fecha": dias["fecha"].to_numpy(), "Día": dias["dia"].str.capitalize().to_numpy(),
        "Tipo de día": dias["tipo_dia"].to_numpy(), "Régimen": dias["regimen"].to_numpy(),
        "Estado": dias["estado"].to_numpy(),
        "Horas trabajadas": dias["minutos_trabajados"].map(_horas).to_numpy(),
        "Supl. 50 % (h)": dias["min_supl_50"].map(_horas).to_numpy(),
        "Supl. 100 % (h)": dias["min_supl_100"].map(_horas).to_numpy(),
        "Extraord. 100 % (h)": dias["min_extra_100"].map(_horas).to_numpy(),
        "Remuneración (USD)": dias["remuneracion"].to_numpy(),
        "Valor hora": dias["valor_hora"].to_numpy(),
        "Supl. 50 % (USD)": dias["valor_supl_50"].to_numpy(),
        "Supl. 100 % (USD)": dias["valor_supl_100"].to_numpy(),
        "Extraord. 100 % (USD)": dias["valor_extra_100"].to_numpy(),
        "Valor del día (USD)": dias["valor_total"].to_numpy(),
        "Exacto del día (referencia)": dias["valor_total_exacto"].to_numpy(),
        "Motivo": dias["motivo"].to_numpy(), "Alertas": dias["alertas"].to_numpy(),
        "Base legal": dias["base_legal"].to_numpy(),
    })


def _tabla_liquidacion(liq: pd.DataFrame) -> pd.DataFrame:
    """Liquidación mensual = suma de los importes diarios ya redondeados."""
    return pd.DataFrame({
        **_trabajador(liq), "Año": liq["anio"].to_numpy(), "Mes": liq["mes"].to_numpy(),
        "Remuneración (USD)": liq["remuneracion"].to_numpy(),
        "Jornadas calculadas": liq["jornadas_calculadas"].to_numpy(),
        "Jornadas en revisión": liq["jornadas_revision"].to_numpy(),
        "Supl. 50 % (h)": liq["min_supl_50"].map(_horas).to_numpy(),
        "Supl. 50 % (USD)": liq["valor_supl_50"].to_numpy(),
        "Supl. 100 % (h)": liq["min_supl_100"].map(_horas).to_numpy(),
        "Supl. 100 % (USD)": liq["valor_supl_100"].to_numpy(),
        "Extraord. 100 % (h)": liq["min_extra_100"].map(_horas).to_numpy(),
        "Extraord. 100 % (USD)": liq["valor_extra_100"].to_numpy(),
        "TOTAL (USD)": liq["total"].to_numpy(),
        "Suma exacta (referencia)": liq["total_exacto"].to_numpy(),
        "Estado": liq["estado_liquidacion"].to_numpy(),
        "Observación": liq["observacion"].to_numpy(),
    })


def resumen_hojas(registros, val, grid, horas, legal=None, liquidacion=None) -> list:
    """Lista (nombre de hoja, número de filas de datos) para mostrar antes de descargar."""
    hojas = [
        ("GRID GENERAL", len(grid)),
        ("MARCACIONES ORIGINALES", len(registros)),
        ("DUPLICADOS", len(_tabla_duplicados(registros))),
        ("MARCACIONES FALLIDAS", len(_tabla_fallidas(registros))),
        ("HORAS ADICIONALES", len(horas.dias)),
        ("OBSERVACIONES", len(val.novedades)),
    ]
    if legal is not None and liquidacion is not None:
        hojas += [(HOJA_LEGAL, len(legal)), (HOJA_LIQUIDACION, len(liquidacion))]
    return hojas


HOJA_LEGAL = "HORAS EXTRA (LEGAL)"
HOJA_LIQUIDACION = "LIQUIDACIÓN MENSUAL"


# ----------------------------------------------------------
# Libro completo
# ----------------------------------------------------------
def generar_excel(registros, val, grid, horas, reglas: dict, nombre_pdf: str = "", generado=None,
                  legal: pd.DataFrame | None = None, liquidacion: pd.DataFrame | None = None) -> bytes:
    """
    Devuelve el contenido del archivo .xlsx listo para descargar.
    `registros`, `val`, `grid` y `horas` deben venir del mismo análisis (mismas reglas).
    `legal` (horas_extra.calcular_horas_extra(...).dias) y `liquidacion` (liquidacion.liquidar(...))
    son opcionales: si se entregan, se agregan las hojas 7 y 8. Para que el GRID GENERAL muestre
    horas y valores, `grid` debe venir de horas_extra.anexar_a_grid.
    """
    generado = generado or datetime.now()
    origen = f"Archivo de origen: {nombre_pdf or '(sin nombre)'} · Generado por {NOMBRE_APP} el {generado:%d/%m/%Y %H:%M}."
    wb = Workbook()
    wb.remove(wb.active)
    wb.properties.title = f"{NOMBRE_APP} · Resultados de marcaciones"       # datos del archivo (Archivo > Información)
    wb.properties.creator = NOMBRE_APP

    # 1) GRID GENERAL
    tg = _tabla_grid(grid)
    formatos = {"Fecha": FORMATO_FECHA, **{e: FORMATO_HORA for e in EVENTOS}, "Observaciones": "texto",
                "Horas trabajadas": FORMATO_HORAS, "Horas extra (legal)": FORMATO_HORAS,
                "Remuneración (USD)": FORMATO_USD, "Valor del día (USD)": FORMATO_USD}
    ws, ultima = _escribir_hoja(wb, "GRID GENERAL", tg, formatos, grid["semaforo"].tolist(), origen=origen)
    ws.column_dimensions[_letra(tg, "Observaciones")].width = ANCHO_MAXIMO
    _nota(ws, ultima + 2, "Celda vacía = no hay una marcación válida para ese evento; no se inventan horarios.")
    _nota(ws, ultima + 3, _texto_reglas(reglas))
    _nota(ws, ultima + 4, origen)

    # 2) MARCACIONES ORIGINALES
    to = _tabla_originales(registros)
    _escribir_hoja(
        wb, "MARCACIONES ORIGINALES", to,
        {"Fecha": FORMATO_FECHA, "Hora": FORMATO_HORA},
        [SEVERIDAD_SITUACION.get(s) for s in to["Situación"]], origen=origen,
    )

    # 3) DUPLICADOS
    td = _tabla_duplicados(registros)
    _escribir_hoja(wb, "DUPLICADOS", td, {"Fecha": FORMATO_FECHA, "Hora": FORMATO_HORA},
                   ["amarillo"] * len(td), "No se detectaron marcaciones duplicadas.", origen)

    # 4) MARCACIONES FALLIDAS
    tf = _tabla_fallidas(registros)
    _escribir_hoja(wb, "MARCACIONES FALLIDAS", tf, {"Fecha": FORMATO_FECHA, "Hora": FORMATO_HORA},
                   ["rojo"] * len(tf), "No se detectaron marcaciones fallidas.", origen)

    # 5) HORAS ADICIONALES (con totales como fórmulas de Excel)
    th = _tabla_horas(horas)
    formatos = {
        "Fecha": FORMATO_FECHA, "Salida de la jornada": FORMATO_HORA, "Motivo": "texto",
        "Tiempo posterior (definitivo)": FORMATO_DURACION, "Referencial (no se suma)": FORMATO_DURACION,
        "Acumulado definitivo": FORMATO_DURACION,
    }
    sev = [{"Definitivo": "verde", "No definitivo": "amarillo"}.get(e, "gris") for e in th["Estado del cálculo"]]
    ws, ultima = _escribir_hoja(wb, "HORAS ADICIONALES", th, formatos, sev, "No hay jornadas con marcaciones.", origen)
    if len(th):
        fila_total = ultima + 2
        _nota(ws, fila_total, "TOTAL (solo jornadas con cálculo definitivo)", negrita=True)
        # Las columnas se buscan por nombre: si se agregan columnas, la fórmula sigue sumando la correcta.
        # SUM ignora las celdas vacías.
        for nombre in ("Tiempo posterior (definitivo)", "Referencial (no se suma)"):
            letra = _letra(th, nombre)
            celda = ws[f"{letra}{fila_total}"]
            celda.value = f"=SUM({letra}{FILA_ENCABEZADO + 1}:{letra}{ultima})"
            celda.number_format = FORMATO_DURACION
            celda.font = Font(bold=True)
        ultima_nota = fila_total + 1
    else:
        ultima_nota = ultima + 1
    _nota(ws, ultima_nota + 1, "Tiempo posterior = MAX(0, salida − 16:30). No equivale a horas suplementarias o "
                               "extraordinarias reconocidas: eso depende de autorizaciones y reglas laborales.")
    _nota(ws, ultima_nota + 2, "Definitivo: jornada con las 4 marcaciones, sin ambigüedad y con horarios coherentes. "
                               "Referencial: hay salida pero el día no cumple eso; no se suma al total.")
    _nota(ws, ultima_nota + 3, _texto_reglas(reglas))
    _nota(ws, ultima_nota + 4, origen)

    # 6) OBSERVACIONES
    tob = _tabla_observaciones(val)
    ws, _ = _escribir_hoja(wb, "OBSERVACIONES", tob, {"Fecha": FORMATO_FECHA, "Detalle": "texto"},
                           val.novedades["severidad"].tolist(), "No se detectaron novedades.", origen)
    ws.column_dimensions[_letra(tob, "Detalle")].width = ANCHO_MAXIMO

    if legal is not None and liquidacion is not None:
        _hojas_legales(wb, legal, liquidacion, origen)

    salida = BytesIO()
    wb.save(salida)
    return salida.getvalue()


def _hojas_legales(wb: Workbook, legal: pd.DataFrame, liquidacion: pd.DataFrame, origen: str) -> None:
    """Hojas 7 y 8: cálculo legal por jornada y liquidación mensual."""
    # 7) HORAS EXTRA (LEGAL)
    tl = _tabla_horas_extra(legal)
    horas = {c: FORMATO_HORAS for c in tl.columns if c.endswith("(h)") or c == "Horas trabajadas"}
    exactos = {"Valor hora": FORMATO_USD_EXACTO, "Exacto del día (referencia)": FORMATO_USD_EXACTO,
               **{c: FORMATO_USD for c in ("Supl. 50 % (USD)", "Supl. 100 % (USD)", "Extraord. 100 % (USD)",
                                           "Valor del día (USD)")}}
    formatos = {"Fecha": FORMATO_FECHA, "Remuneración (USD)": FORMATO_USD, "Motivo": "texto", "Alertas": "texto",
                **horas, **exactos}
    ws, ultima = _escribir_hoja(wb, HOJA_LEGAL, tl, formatos, legal["semaforo"].tolist(),
                                "No hay jornadas con marcaciones.", origen)
    _nota(ws, ultima + 2, "Régimen: Código del Trabajo. Suplementarias = tiempo efectivo sobre 8 h en días laborables "
                          "(art. 47 y 55: 50 % hasta las 24:00; 100 % de 00:00 a 06:00). Extraordinarias = horas en días "
                          "de descanso incluidos (art. 55 num. 4: 100 %). Valor hora = remuneración ÷ 240.")
    _nota(ws, ultima + 3, "Redondeo diario: el importe de cada concepto del día se redondea a 2 decimales (tercer decimal "
                          "≥ 5 sube; < 5 se mantiene). Las horas conservan sus minutos. «Exacto del día» es solo una "
                          "referencia para auditar. Las jornadas «Requiere revisión» no se calculan.")
    _nota(ws, ultima + 4, "El PDF no indica si las horas fueron autorizadas (art. 55) ni el régimen laboral real: "
                          "verificar fuera del sistema.")
    _nota(ws, ultima + 5, origen)

    # 8) LIQUIDACIÓN MENSUAL (con totales como fórmulas)
    tq = _tabla_liquidacion(liquidacion)
    columnas_usd = ["Supl. 50 % (USD)", "Supl. 100 % (USD)", "Extraord. 100 % (USD)", "TOTAL (USD)"]
    formatos = {**{c: FORMATO_HORAS for c in tq.columns if c.endswith("(h)")},
                **{c: FORMATO_USD for c in columnas_usd},
                "Suma exacta (referencia)": FORMATO_USD_EXACTO, "Observación": "texto"}
    color = {"Completa": "verde", "Parcial": "amarillo", "Incompleta": "gris"}
    ws, ultima = _escribir_hoja(wb, HOJA_LIQUIDACION, tq, formatos,
                                [color.get(e) for e in liquidacion["estado_liquidacion"]],
                                "No hay jornadas calculadas.", origen)
    fila_nota = ultima + 2
    if len(tq):
        fila_total = ultima + 2
        _nota(ws, fila_total, "TOTAL DEL PERÍODO", negrita=True)
        for nombre in [c for c in tq.columns if c.endswith("(h)")] + columnas_usd:
            letra = _letra(tq, nombre)
            celda = ws[f"{letra}{fila_total}"]
            celda.value = f"=SUM({letra}{FILA_ENCABEZADO + 1}:{letra}{ultima})"
            celda.number_format = formatos[nombre]
            celda.font = Font(bold=True)
        fila_nota = fila_total + 2
    _nota(ws, fila_nota, "Redondeo diario: cada importe diario se redondeó a 2 decimales (tercer decimal ≥ 5 sube; < 5 se "
                         "mantiene). Cada concepto del mes es la SUMA de esos importes (no se vuelve a redondear) y el "
                         "TOTAL es la suma de los conceptos. Horas, minutos y valor hora no se redondean.")
    _nota(ws, fila_nota + 1, "Parcial: el mes tiene jornadas en revisión que no están incluidas. Incompleta: hay jornadas "
                             "calculadas sin remuneración registrada.")
    _nota(ws, fila_nota + 2, origen)
