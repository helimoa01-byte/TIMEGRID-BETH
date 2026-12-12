"""
TIMEGRID BETH
Sistema inteligente de extracción y análisis de marcaciones laborales.

Interfaz principal (Streamlit). Páginas: Dashboard, Cargar PDF, Grid de jornadas, Validación,
Horas adicionales, Consulta y Exportar. La lógica vive en modules/; este archivo solo la
conecta con la pantalla.
"""

import base64
import html
import json
from datetime import datetime
from functools import partial
from pathlib import Path

import pandas as pd
import streamlit as st
from PIL import Image
from st_aggrid import AgGrid, GridOptionsBuilder, JsCode

from modules.config import (
    COL_CODIGO, COL_NOMBRE, COLOR_SEVERIDAD, ICONO_PESTANA, LOGO_WEB, MAX_ARCHIVOS, MIN_ARCHIVOS,
    NOMBRE_APP, REGLA_POR_EVENTO, SUBTITULO, TIPOS_REGISTRO,
)
from modules.calendario import (
    CATEGORIAS, RUTA_AJUSTES, RUTA_CALENDARIO, TIPOS_POR_DEFECTO, TIPOS_SELECCIONABLES, anotar_jornadas,
    calendario_periodo, cargar_ajustes, cargar_calendario, dias_descanso, guardar_ajustes,
    guardar_calendario, revisar_calendario,
)
from modules.despliegue import aviso_datos_temporales, aviso_privacidad_carga
from modules.remuneraciones import (
    ErrorRemuneracion, eliminar_remuneracion, historial, registrar_remuneracion, resumen_actual,
    tabla_vigencias,
)
from modules.horas_extra import (
    EST_CALCULADO, EST_EXCLUIDO, EST_REVISION, anexar_a_grid, calcular_horas_extra,
)
from modules.liquidacion import LIQ_COMPLETA, LIQ_INCOMPLETA, LIQ_PARCIAL, liquidar, totales
from modules.periodos import (
    describir_periodo, filtrar_periodo, nombre_mes, periodos_disponibles, rangos_revision,
)
from modules.carga_multiple import (
    NIVEL_AVISO, NIVEL_ERROR, combinar, lote_bloqueado, marcar_repetidos, procesar_archivo,
    revisar_lote, tabla_archivos,
)
from modules.data_cleaner import limpiar
from modules.validation import TIPOS_NOVEDAD, validar
from modules.grid_builder import EVENTOS, construir_grid, detalle_jornada, vista_grid
from modules.overtime import calcular_horas, vista_horas
from modules.charts import (
    grafico_distribucion, grafico_horas_extra_mensual, grafico_novedades, grafico_tiempo_posterior,
)
from modules.consulta import REVISIONES, filtrar_registros, tabla_jornadas
from modules.excel_export import generar_excel, resumen_hojas

# ----------------------------------------------------------
# 1. Configuración de la página (siempre debe ser la PRIMERA
#    instrucción de Streamlit del archivo)
# ----------------------------------------------------------
st.set_page_config(
    page_title=NOMBRE_APP,
    page_icon=Image.open(ICONO_PESTANA) if ICONO_PESTANA.exists() else "🗓️",   # si falta el archivo, usa el emoji
    layout="wide",
    initial_sidebar_state="expanded",
)

RUTA_CSS = Path(__file__).parent / "assets" / "styles.css"


# ----------------------------------------------------------
# 2. Funciones de apoyo
# ----------------------------------------------------------
def cargar_css() -> None:
    """Lee styles.css e lo inyecta en la página."""
    if RUTA_CSS.exists():
        css = RUTA_CSS.read_text(encoding="utf-8")
        st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
    else:
        st.warning(f"No se encontró el archivo de estilos: {RUTA_CSS}")


def formatear_tamano(num_bytes: int) -> str:
    """Convierte bytes a un texto legible (KB o MB)."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"

@st.cache_data(show_spinner=False)
def procesar_pdf(nombre: str, pdf_bytes: bytes):
    """
    Lee y extrae UN PDF del lote. Streamlit guarda el resultado en caché: si el usuario
    añade un archivo nuevo, los que ya estaban no se vuelven a procesar.
    """
    return procesar_archivo(nombre, pdf_bytes)

def tarjeta(icono: str, etiqueta: str, valor: str, tipo: str = "") -> str:
    """Devuelve el HTML de una tarjeta estadística. tipo: ok | error | aviso | neutro"""
    return (
        f'<div class="stat-card {tipo}">'
        f'<div class="icono">{icono}</div>'
        f'<div class="etiqueta">{etiqueta}</div>'
        f'<div class="valor">{valor}</div>'
        f"</div>"
    )


def mostrar_tarjetas(tarjetas: list[tuple]) -> None:
    """Dibuja una fila de tarjetas. Cada elemento: (icono, etiqueta, valor, tipo)."""
    contenido = "".join(tarjeta(*t) for t in tarjetas)
    st.markdown(f'<div class="cards-grid">{contenido}</div>', unsafe_allow_html=True)


def titulo_seccion(titulo: str, descripcion: str) -> None:
    st.markdown(
        f'<div class="seccion-titulo">{titulo}</div>'
        f'<div class="seccion-desc">{descripcion}</div>',
        unsafe_allow_html=True,
    )


def estado_vacio(icono: str, titulo: str, mensaje: str) -> None:
    st.markdown(
        f'<div class="empty-state"><div class="icono">{icono}</div>'
        f'<div class="titulo">{titulo}</div><div>{mensaje}</div></div>',
        unsafe_allow_html=True,
    )


@st.cache_data(show_spinner=False)
def logo_como_texto() -> str | None:
    """
    Lee el logotipo UNA vez y lo convierte en texto base64 para incrustarlo en el HTML.
    (Streamlit no sirve imágenes sueltas dentro de st.markdown; así viajan dentro de la propia página.)
    Devuelve None si el archivo no existe: la aplicación sigue funcionando sin logo.
    """
    if not LOGO_WEB.exists():
        return None
    return "data:image/png;base64," + base64.b64encode(LOGO_WEB.read_bytes()).decode("ascii")


def mostrar_encabezado() -> None:
    logo = logo_como_texto()
    # El logo se ajusta solo por altura (CSS): el ancho se calcula solo y nunca se deforma.
    imagen = f'<div class="hero-logo"><img src="{logo}" alt="Logotipo {NOMBRE_APP}"></div>' if logo else ""
    st.markdown(
        f'<div class="hero">'
        f'<div class="hero-textos">'
        f'<div class="titulo">{NOMBRE_APP}</div>'
        f'<div class="subtitulo">{SUBTITULO}.</div>'
        f"</div>"
        f"</div>",
        unsafe_allow_html=True,
    )


# ----------------------------------------------------------
# 3. Memoria de la aplicación (session_state)
#    Streamlit re-ejecuta todo el script en cada clic.
#    session_state guarda lo que no debe perderse entre ejecuciones.
# ----------------------------------------------------------
# "archivos": lista de (nombre, bytes) de los PDF cargados. Se guarda aquí porque el cuadro de
# carga se vacía al cambiar de página; así el lote no se pierde al navegar.
if "archivos" not in st.session_state:
    st.session_state["archivos"] = []
    st.session_state["lote"] = []            # ArchivoProcesado de cada PDF
    st.session_state["mensajes_lote"] = []   # avisos de la revisión del lote
    st.session_state["extraccion"] = None    # todas las marcaciones del lote, juntas

TODOS = "__todos__"                          # valor del selector cuando no se filtra por trabajador
if "trabajador" not in st.session_state:
    st.session_state["trabajador"] = TODOS
# Tipos de día que cuentan para horas extraordinarias
if "tipos_extra" not in st.session_state:
    st.session_state["tipos_extra"] = list(TIPOS_POR_DEFECTO)
# Período consultado. None = sin filtro ("todos los años" / "todos los meses").
if "anio" not in st.session_state:
    st.session_state["anio"] = None
    st.session_state["mes"] = None

if "reglas" not in st.session_state:
    st.session_state["reglas"] = dict(REGLA_POR_EVENTO)

# ----------------------------------------------------------
# 4. Páginas
# ----------------------------------------------------------
def pagina_dashboard() -> None:
    titulo_seccion("Dashboard", "Resumen general de las marcaciones procesadas.")

    analisis = calcular_analisis()      # None si todavía no hay marcaciones extraídas

    if analisis is None:
        # Sin datos reales no se muestra ninguna cifra: solo guiones.
        mostrar_tarjetas([
            ("📅", "Total de días procesados", "—", ""),
            ("🧾", "Total de marcaciones extraídas", "—", ""),
            ("✅", "Marcaciones correctas", "—", "ok"),
            ("🔁", "Marcaciones duplicadas", "—", "aviso"),
            ("❌", "Marcaciones fallidas", "—", "error"),
            ("⚠️", "Jornadas incompletas", "—", "neutro"),
            ("⏱️", "Tiempo adicional acumulado", "—", ""),
        ])
        leyenda_colores()
        if not st.session_state["archivos"]:
            estado_vacio("📄", "Aún no hay PDF cargados",
                         "Ve a <b>Cargar PDF</b> en el menú lateral para comenzar.")
        else:
            estado_vacio("🔍", "Los PDF cargados no contienen marcaciones utilizables",
                         "Revisa la página <b>Cargar PDF</b> para ver qué se pudo leer.")
        return

    registros, val = analisis
    horas = calcular_horas(armar_grid(registros, val), val)
    r = val.resumen

    mostrar_tarjetas([
        ("📅", "Total de días procesados", str(r["dias_con_registros"]), ""),
        ("🧾", "Total de marcaciones extraídas", str(r["total_registros"]), ""),
        ("✅", "Marcaciones correctas", str(r["validas"]), "ok"),
        ("🔁", "Marcaciones duplicadas", str(r["duplicadas"]), "aviso"),
        ("❌", "Marcaciones fallidas", str(r["fallidas"] + r["sin_dedo"]), "error"),
        ("⚠️", "Jornadas incompletas", str(r["dias_incompletos"]), "neutro"),
        ("⏱️", "Tiempo posterior acumulado (definitivo)", horas.resumen["total_texto"], ""),
    ])
    st.caption(
        "Correctas: resultado OK en las cuatro marcaciones de la jornada (registros de otro tipo, como "
        "PERMISO, se cuentan aparte). Fallidas incluye «Fallido» y «No puso Ded». El tiempo posterior "
        "suma solo jornadas con cálculo definitivo y no equivale a horas suplementarias reconocidas."
    )
    leyenda_colores()

    columna_izq, columna_der = st.columns(2)
    with columna_izq:
        st.markdown("#### Distribución de marcaciones")
        st.caption("Destino de cada marcación extraída. Las barras suman el total.")
        figura = grafico_distribucion(r["situaciones"])
        if figura is not None:
            st.plotly_chart(figura, width="stretch", config={"displayModeBar": False})
    with columna_der:
        st.markdown("#### Novedades detectadas")
        st.caption("Cantidad por tipo. Una misma jornada puede tener varias.")
        figura = grafico_novedades(r["novedades_por_tipo"])
        if figura is None:
            st.success("No se detectaron novedades.")
        else:
            st.plotly_chart(figura, width="stretch", config={"displayModeBar": False})

    st.markdown("#### Tiempo posterior a las 16:30 por jornada")
    st.caption(
        "Cada barra es una jornada. Las oscuras tienen cálculo definitivo y se suman al acumulado; "
        "las claras son solo referenciales (faltan datos o hay ambigüedad) y no se suman."
    )
    figura = grafico_tiempo_posterior(horas.dias)
    if figura is None:
        st.info("Ninguna jornada tiene una hora de salida válida para calcular.")
    else:
        st.plotly_chart(figura, width="stretch", config={"displayModeBar": False})

    # ---- Cálculo legal (horas suplementarias / extraordinarias y valores) ----
    st.markdown("#### Horas extraordinarias · cálculo legal")
    grid = armar_grid(registros, val)
    legal = calcular_horas_extra(grid, val, tabla_vigencias())
    liq = liquidar(legal.dias)
    t, rl = totales(liq), legal.resumen
    mostrar_tarjetas([
        ("✅", "Jornadas con cálculo legal", str(rl["calculadas"]), "ok"),
        ("🔍", "Jornadas en revisión", str(rl["revision"]), "aviso" if rl["revision"] else "neutro"),
        ("🕔", "Horas suplementarias", f"{(rl['min_supl_50'] + rl['min_supl_100']) / 60:.2f} h", ""),
        ("📅", "Horas extraordinarias", f"{rl['min_extra_100'] / 60:.2f} h", ""),
        ("💵", "Total liquidado (USD)",
         f"{t['total']:,.2f}" if t["total"] is not None else "— sin remuneraciones", ""),
    ])
    st.caption(
        "Según el Código del Trabajo: suplementarias = tiempo efectivo sobre 8 h en días laborables; "
        "extraordinarias = horas en días de descanso incluidos en el Calendario. El importe de cada día se redondea "
        "a 2 decimales y el total es la suma de esos importes. Las jornadas en revisión no se incluyen. "
        "Detalle en «Horas extraordinarias»."
    )
    if rl["sin_remuneracion"]:
        st.warning(f"{rl['sin_remuneracion']} jornada(s) calculada(s) no tienen remuneración: regístrala en "
                   "«Remuneraciones» para obtener sus valores.")
    figura = grafico_horas_extra_mensual(liq)
    if figura is None:
        st.info("No hay horas suplementarias ni extraordinarias calculadas en este período.")
    else:
        st.plotly_chart(figura, width="stretch", config={"displayModeBar": False})


def mostrar_resultado_lectura(nombre: str, pdf_bytes: bytes, resultado) -> None:
    """Muestra mensajes, tarjetas y vista previa del texto extraído."""
    if not resultado.exitoso:
        st.error(f"No se pudo procesar el PDF. {resultado.error}")
        return

    # Mensajes de estado (del más grave al menos grave)
    if resultado.necesita_ocr:
        st.warning(
            f"Las páginas {resultado.paginas_ocr} parecen escaneadas (son imágenes sin "
            "texto). Para leerlas se necesita OCR, que no está incluido en esta versión."
        )
    if resultado.errores_pagina:
        st.warning("No se pudieron leer algunas páginas: " + "; ".join(resultado.errores_pagina))
    if not resultado.necesita_ocr and not resultado.errores_pagina:
        st.success(f"PDF procesado: se leyeron las {resultado.num_paginas} páginas correctamente.")

    total_lineas = sum(len(p.texto.splitlines()) for p in resultado.paginas)
    hay_ocr = resultado.necesita_ocr

    mostrar_tarjetas([
        ("📄", "Nombre del archivo", html.escape(nombre), ""),
        ("💾", "Tamaño del documento", formatear_tamano(len(pdf_bytes)), ""),
        ("📑", "Páginas del documento", str(resultado.num_paginas), ""),
        ("✅", "Páginas con texto", str(len(resultado.paginas_con_texto)), "ok"),
        ("🖼️", "Páginas que requieren OCR", str(len(resultado.paginas_ocr)), "aviso" if hay_ocr else "neutro"),
        ("🧾", "Líneas de texto leídas", str(total_lineas), ""),
    ])

    with st.expander("Vista previa del texto extraído (verificación)"):
        numero = st.number_input(
            "Página a revisar", min_value=1, max_value=resultado.num_paginas, value=1, step=1,
        )
        pagina = resultado.paginas[int(numero) - 1]
        if pagina.requiere_ocr:
            st.warning("Esta página es una imagen: no hay texto que mostrar sin OCR.")
        elif not pagina.tiene_texto:
            st.info("Esta página está en blanco o tiene muy poco texto.")
        else:
            st.code(pagina.texto, language=None)

def vista_registros(df):
    """Prepara los registros para mostrarlos (se conservan fecha y hora como tales para ordenar bien)."""
    return df.drop(columns=["fecha_hora", "es_ok"])

def mostrar_resultado_extraccion(ext) -> None:
    st.markdown('<div class="seccion-titulo">Marcaciones extraídas</div>', unsafe_allow_html=True)

    # 1) Conciliación: ¿se perdió alguna línea?
    resumen = (
        f"{ext.total_lineas} líneas leídas = {ext.num_registros} marcaciones "
        f"+ {ext.num_ignoradas} líneas de encabezado/página "
        f"+ {ext.num_no_reconocidas} no reconocidas."
    )
    if ext.cuadra:
        st.success("Conciliación correcta: " + resumen)
    else:
        st.error("La conciliación NO cuadra, hay líneas sin clasificar. " + resumen)

    if ext.num_no_reconocidas:
        st.warning(
            f"Hay {ext.num_no_reconocidas} línea(s) que parecen datos pero no se pudieron "
            "interpretar. Revísalas abajo; no se descartaron."
        )

    empleados = ext.metadatos.get("empleados", [])
    if len(empleados) > 1 and "archivos" not in ext.metadatos:
        # Solo es extraño dentro de UN archivo; en el lote combinado es lo esperado.
        st.warning("El PDF contiene más de un empleado. Sus marcaciones se separan por código: "
                   + "; ".join(empleados))
    if len(empleados) == 1:
        tarjeta_empleado = ("👤", "Empleado", html.escape(empleados[0]), "")
    elif empleados:
        tarjeta_empleado = ("👥", "Trabajadores", str(len(empleados)), "")
    else:
        tarjeta_empleado = ("👤", "Empleado", "No identificado", "")

    # 2) Tarjetas
    resultados = ext.conteo("resultado_cat")
    eventos = ext.conteo("evento")
    mostrar_tarjetas([
        tarjeta_empleado,
        ("🧾", "Marcaciones extraídas", str(ext.num_registros), ""),
        ("✅", "Resultado OK", str(resultados.get("OK", 0)), "ok"),
        ("❌", "Resultado Fallido", str(resultados.get("Fallido", 0)), "error"),
        ("✋", "Resultado No puso Ded", str(resultados.get("No puso Ded", 0)), "aviso"),
        ("❔", "Otros resultados", str(resultados.get("Otro", 0)), "neutro"),
        ("🔀", "Tipos fuera de las 4 marcaciones", str(eventos.get("OTRO", 0)), "aviso"),
        ("🚫", "Líneas no reconocidas", str(ext.num_no_reconocidas), "error" if ext.num_no_reconocidas else "neutro"),
    ])

    # 3) Tablas de verificación
    with st.expander(f"Ver las {ext.num_registros} marcaciones extraídas"):
        st.dataframe(vista_registros(ext.registros), column_config=config_columnas(ext.registros),
                     width="stretch", hide_index=True)

    if ext.num_no_reconocidas:
        with st.expander(f"Líneas no reconocidas ({ext.num_no_reconocidas})", expanded=True):
            st.dataframe(ext.no_reconocidas, width="stretch", hide_index=True)

    with st.expander(f"Líneas ignoradas: encabezados y números de página ({ext.num_ignoradas})"):
        st.dataframe(ext.ignoradas, width="stretch", hide_index=True)

def pagina_carga() -> None:
    titulo_seccion(
        "Cargar PDF",
        f"Selecciona los reportes de marcaciones (de {MIN_ARCHIVOS} a {MAX_ARCHIVOS} PDF, uno por trabajador).",
    )
    aviso_privacidad_carga()

    subidos = st.file_uploader(
        "Reportes de marcaciones (PDF)",
        type=["pdf"],
        accept_multiple_files=True,          # permite elegir varios archivos a la vez
        help="Puedes seleccionar varios archivos juntos o arrastrarlos todos al recuadro.",
    )

    if subidos:
        # Lista de (nombre, bytes). Si cambió respecto a lo guardado, se reemplaza el lote y
        # se vuelve a ejecutar la página: así el menú lateral ya muestra los trabajadores nuevos.
        nuevos = [(f.name, f.getvalue()) for f in subidos]
        if nuevos != st.session_state["archivos"]:
            st.session_state["archivos"] = nuevos
            st.session_state["trabajador"] = TODOS
            st.session_state.pop("_trabajador", None)
            st.session_state["anio"] = st.session_state["mes"] = None
            for clave in ("_anio", "_mes"):
                st.session_state.pop(clave, None)     # el selector vuelve a «Todos»
            st.rerun()
    elif st.session_state["archivos"]:
        # El cuadro está vacío (por ejemplo, al volver desde otra página) pero hay un lote en memoria.
        st.info(f"Se mantiene en memoria un lote de **{len(st.session_state['archivos'])}** archivo(s). "
                "Puedes seguir trabajando con él o seleccionar otros archivos para reemplazarlo.")
        if st.button("Quitar todos los archivos de la memoria"):
            st.session_state["archivos"] = []
            st.session_state["trabajador"] = TODOS
            st.session_state.pop("_trabajador", None)
            st.session_state["anio"] = st.session_state["mes"] = None
            for clave in ("_anio", "_mes"):
                st.session_state.pop(clave, None)
            st.rerun()
    else:
        estado_vacio(
            "📥", "Ningún archivo seleccionado",
            "Arrastra los PDF al recuadro de arriba o usa el botón de búsqueda.",
        )
        return

    lote = st.session_state["lote"]
    mensajes = st.session_state["mensajes_lote"]

    # 1) Mensajes de la revisión del lote (del más grave al menos grave)
    for nivel, texto in mensajes:
        {NIVEL_ERROR: st.error, NIVEL_AVISO: st.warning}.get(nivel, st.info)(texto)
    if lote_bloqueado(mensajes):
        return
    usables = [a for a in lote if a.utilizable]
    if usables and not any(n in (NIVEL_ERROR, NIVEL_AVISO) for n, _ in mensajes):
        st.success(f"Lote procesado: {len(usables)} archivo(s) leídos y separados por trabajador.")

    # 2) Tarjetas del lote
    ext = st.session_state["extraccion"]
    mostrar_tarjetas([
        ("📚", "Archivos cargados", str(len(lote)), ""),
        ("✅", "Archivos incluidos", str(len(usables)), "ok"),
        ("⛔", "Archivos excluidos", str(len(lote) - len(usables)), "error" if len(lote) > len(usables) else "neutro"),
        ("👥", "Trabajadores", str(len(trabajadores_disponibles())), ""),
        ("🧾", "Marcaciones extraídas", str(ext.num_registros if ext else 0), ""),
        ("💾", "Tamaño total", formatear_tamano(sum(a.tamano for a in lote)), ""),
    ])

    # 3) Una fila por archivo
    st.markdown("#### Archivos del lote")
    st.caption("Cada PDF se procesa por separado. «Meses» indica cuántos meses distintos contiene el reporte.")
    tabla = tabla_archivos(lote)
    severidad = {"Correcto": "verde", "Repetido (se ignora)": "amarillo", "Revisar trabajador": "amarillo",
                 "Sin marcaciones": "gris"}
    mostrar_tabla(tabla, [severidad.get(e, "rojo") for e in tabla["Estado"]])

    # 4) Detalle de un archivo (la misma verificación que antes se hacía con un solo PDF)
    nombres = [a.nombre for a in lote]
    elegido = st.selectbox("Revisar la lectura de un archivo", nombres, index=None,
                           placeholder="Elige un archivo", key="carga_archivo_detalle")
    if elegido is not None:
        a = lote[nombres.index(elegido)]
        datos = dict(st.session_state["archivos"])[elegido]
        mostrar_resultado_lectura(a.nombre, datos, a.lectura)
        if a.extraccion is not None:
            mostrar_resultado_extraccion(a.extraccion)

    # 5) Conciliación de TODO el lote
    if ext is not None:
        with st.expander("Conciliación del lote completo (todas las marcaciones juntas)"):
            mostrar_resultado_extraccion(ext)


def mostrar_grid_interactivo(vista) -> None:
    """Dibuja el Grid con AgGrid: ordenable, filtrable, con color por fila según el semáforo."""
    # Funciones JavaScript que AgGrid ejecuta en el navegador para dar formato a cada celda.
    # Recuerda: se escriben en JavaScript, no en Python.
    colores = json.dumps(COLOR_SEVERIDAD)
    color_fila = JsCode(
        "function(p) { const c = " + colores + "; "
        "return { 'background-color': c[p.data.semaforo] || 'white' }; }"
    )
    fecha_dd_mm_aaaa = JsCode(
        "function(p) { if (!p.value) return ''; const t = p.value.split('-'); "
        "return t[2] + '/' + t[1] + '/' + t[0]; }"
    )
    guion_si_vacia = JsCode("function(p) { return p.value ? p.value : '—'; }")
    gris_si_vacia = JsCode(
        "function(p) { return p.value ? { 'textAlign': 'center' } "
        ": { 'textAlign': 'center', 'color': '#9A9AA5' }; }"
    )

    gb = GridOptionsBuilder.from_dataframe(vista)
    gb.configure_default_column(
        sortable=True, filter=True, resizable=True,
        wrapHeaderText=True, autoHeaderHeight=True,      # los encabezados largos pasan a 2 líneas
    )
    # minWidth impide que AgGrid comprima una columna hasta volverla ilegible
    gb.configure_column("Trabajador", minWidth=230, pinned="left")
    gb.configure_column("Identificación", minWidth=105, pinned="left")
    gb.configure_column("Fecha", valueFormatter=fecha_dd_mm_aaaa, minWidth=115, pinned="left")
    a_la_derecha = {"textAlign": "right"}
    for columna in ("Horas trabajadas", "Horas extra (legal)", "Remuneración", "Valor del día (USD)"):
        if columna in vista:
            gb.configure_column(columna, minWidth=120, cellStyle=a_la_derecha)
    gb.configure_column("Día", minWidth=110)
    for evento in EVENTOS:
        gb.configure_column(evento, valueFormatter=guion_si_vacia, cellStyle=gris_si_vacia, minWidth=120)
    gb.configure_column("Estado", minWidth=170)
    gb.configure_column("Marcaciones en el PDF", minWidth=120, type=["numericColumn"])
    gb.configure_column("Observaciones", flex=1, minWidth=280, tooltipField="Observaciones")
    gb.configure_column("semaforo", hide=True)       # solo sirve para colorear la fila
    gb.configure_grid_options(getRowStyle=color_fila, tooltipShowDelay=300)

    alto = min(520, 70 + 30 * len(vista))     # se ajusta al número de filas, con un máximo
    AgGrid(vista, gridOptions=gb.build(), height=alto, allow_unsafe_jscode=True, key="grid_jornadas")


def pagina_grid() -> None:
    titulo_seccion("Grid de jornadas", "Una fila por trabajador y fecha: marcaciones, horas y valores.")

    if calcular_analisis() is None:
        estado_vacio(
            "📄", "Todavía no hay marcaciones",
            "Carga un PDF en <b>Cargar PDF</b> para construir el Grid.",
        )
        return

    selector_reglas()
    registros, val = calcular_analisis()      # después del selector: ya usa la regla vigente
    grid = armar_grid(registros, val)
    # El Grid muestra también horas trabajadas, horas extra, remuneración y valor del día
    grid = anexar_a_grid(grid, calcular_horas_extra(grid, val, tabla_vigencias()).dias)
    r = val.resumen

    mostrar_tarjetas([
        ("📅", "Fechas en el Grid", str(len(grid)), ""),
        ("🕘", "Marcaciones en el Grid", str(r["en_grid"]), "ok"),
        ("✅", "Jornadas completas", str(r["dias_completos"]), "ok"),
        ("⚠️", "Jornadas incompletas", str(r["dias_incompletos"]), "neutro"),
        ("🕳️", "Días laborables sin registros", str(r["fechas_sin_registros"]), "neutro"),
    ])
    leyenda_colores()
    st.caption(
        "Cada celda vacía (—) significa que no hay una marcación válida: el sistema no inventa horas. "
        "Haz clic en un encabezado para ordenar; el menú del encabezado permite filtrar."
    )

    estados = st.multiselect(
        "Filtrar por estado de la jornada (vacío = todas)",
        ["Completa", "Incompleta", "Sin marcaciones válidas", "Sin registros", "Día de descanso"],
        key="grid_filtro_estado",
    )
    mostrado = grid if not estados else grid[grid["estado_dia"].isin(estados)]
    if mostrado.empty:
        st.info("No hay jornadas con este filtro.")
    else:
        mostrar_grid_interactivo(vista_grid(mostrado))
        st.caption(f"Mostrando {len(mostrado)} de {len(grid)} fechas.")

    # ---- Detalle de una jornada ----
    st.markdown("#### Detalle de una jornada")
    # Cada opción es una TUPLA (código, fecha): la fecha sola no identifica la jornada
    # cuando hay varios trabajadores.
    etiquetas = {
        (c, f): f"{f:%d/%m/%Y} · {d} · {n}"
        for c, n, f, d in zip(mostrado[COL_CODIGO], mostrado[COL_NOMBRE], mostrado["fecha"], mostrado["dia"])
    }
    jornada = st.selectbox(
        "Jornada a consultar (puedes escribir para buscar por fecha o nombre)",
        options=list(etiquetas.keys()),
        index=None,
        placeholder="Elige una jornada",
        format_func=lambda clave: etiquetas[clave],
        key="grid_fecha_detalle",
    )
    if jornada is None:
        return

    codigo, fecha = jornada
    fila = grid[(grid[COL_CODIGO] == codigo) & (grid["fecha"] == fecha)].iloc[0]
    st.markdown(f"**{fila[COL_NOMBRE]} ({codigo}) · {fecha:%d/%m/%Y} · {fila['dia']}** — {fila['estado_dia']}")

    tarjetas = []
    for evento, icono in zip(EVENTOS, ["🟢", "🍽️", "↩️", "🏁"]):
        hora = fila[evento]
        tarjetas.append((icono, evento, "—" if hora is None or hora != hora else f"{hora:%H:%M}",
                         "neutro" if hora is None or hora != hora else "ok"))
    mostrar_tarjetas(tarjetas)

    if fila["observaciones"]:
        for obs in fila["observaciones"].split(" | "):
            st.warning(obs)
    else:
        st.success("Sin novedades: jornada completa y limpia.")

    detalle = detalle_jornada(registros, fecha, codigo)
    if detalle.empty:
        st.info("El PDF no tiene ninguna marcación en esta fecha (es un día laborable sin registros).")
    else:
        st.caption(
            "Registros originales de esa fecha, incluidos los que no llegaron al Grid. "
            "La columna situacion indica el destino de cada uno."
        )
        detalle = detalle[COLUMNAS_REGISTROS_VISTA]
        mostrar_tabla(detalle, detalle["situacion"].map(SEVERIDAD_SITUACION).tolist())


SEVERIDAD_SITUACION = {
    "En el Grid": "verde",
    "Válida no elegida": "amarillo",
    "Duplicado": "amarillo",
    "No válida": "rojo",
    "No clasificable": "amarillo",
}

COLUMNAS_REGISTROS_VISTA = [
    "id_registro", COL_CODIGO, COL_NOMBRE, "archivo", "fecha", "hora", "equipo", "tipo_original", "resultado",
    "estado", "situacion", "id_original", "pagina", "linea",
]


def preparar_lote() -> None:
    """
    Procesa los PDF guardados en session_state["archivos"] y deja listo el lote:
    cada archivo por separado (lote), los avisos (mensajes_lote) y todas las marcaciones
    juntas (extraccion). Se llama en cada ejecución; la caché evita repetir trabajo.
    """
    archivos = st.session_state["archivos"]
    lote = [procesar_pdf(nombre, datos) for nombre, datos in archivos]
    marcar_repetidos(lote)
    mensajes = revisar_lote(lote)
    st.session_state["lote"] = lote
    st.session_state["mensajes_lote"] = mensajes
    st.session_state["extraccion"] = None if lote_bloqueado(mensajes) else combinar(lote)


def trabajadores_disponibles() -> dict:
    """{código: nombre} de los trabajadores del lote, ordenados por nombre."""
    ext = st.session_state.get("extraccion")
    if ext is None or ext.registros.empty:
        return {}
    pares = ext.registros[[COL_CODIGO, COL_NOMBRE]].drop_duplicates(COL_CODIGO)
    return dict(sorted(zip(pares[COL_CODIGO], pares[COL_NOMBRE]), key=lambda par: par[1]))


def calcular_analisis():
    """
    Aplica limpieza y validación a las marcaciones del lote. Devuelve (registros, validación) o None.
    Si en el menú lateral se eligió un trabajador, se analiza solo ese. Filtrar ANTES de limpiar
    es correcto porque cada trabajador se procesa sin mezclarse con los demás.
    Lo mismo con el período: cada jornada se decide solo con las marcaciones de su día.
    El lote completo sigue intacto en session_state["extraccion"]; aquí solo se mira una parte.
    """
    ext = st.session_state.get("extraccion")
    if ext is None or ext.registros.empty:
        return None
    marcaciones = marcaciones_del_trabajador()
    anio, mes = st.session_state["anio"], st.session_state["mes"]
    # Dónde buscar días sin marcaciones: el período completo, dentro del reporte de cada uno
    rangos = rangos_revision(marcaciones, anio, mes)
    marcaciones = filtrar_periodo(marcaciones, anio, mes)
    if marcaciones.empty:
        return None
    reglas = st.session_state["reglas"]
    registros = limpiar(marcaciones, reglas)
    return registros, validar(registros, reglas, rangos, dias_descanso(cargar_calendario()))


def armar_grid(registros, val):
    """
    Construye el Grid con el calendario aplicado: tipo de día y si cuenta para extras.
    `partial` "congela" algunos argumentos de una función: anotar(grid) equivale a
    anotar_jornadas(grid, calendario=..., tipos_incluidos=..., ajustes=...).
    """
    anotar = partial(anotar_jornadas, calendario=cargar_calendario(),
                     tipos_incluidos=st.session_state["tipos_extra"], ajustes=cargar_ajustes())
    return construir_grid(registros, val, anotar)


def marcaciones_del_trabajador():
    """Marcaciones del lote del trabajador elegido (o de todos), de TODOS los meses."""
    marcaciones = st.session_state["extraccion"].registros
    codigo = st.session_state["trabajador"]
    if codigo != TODOS:
        marcaciones = marcaciones[marcaciones[COL_CODIGO] == codigo]
    return marcaciones


def guardar_regla(tipo: str) -> None:
    """Se ejecuta al cambiar un selector: copia el valor a la memoria que sobrevive entre páginas."""
    st.session_state["reglas"][tipo] = st.session_state[f"_regla_{tipo}"]


def selector_reglas() -> None:
    st.markdown("#### Regla para elegir entre varias marcaciones válidas")
    st.caption(
        "Si un mismo evento tiene más de una marcación válida en el día, solo una va al Grid. "
        "Las demás no se borran: quedan registradas como novedad."
    )
    columnas = st.columns(len(TIPOS_REGISTRO))
    for columna, (tipo, nombre) in zip(columnas, TIPOS_REGISTRO.items()):
        with columna:
            st.radio(
                nombre,
                options=["primera", "ultima"],
                index=0 if st.session_state["reglas"][tipo] == "primera" else 1,
                format_func=lambda v: "Conservar la primera" if v == "primera" else "Conservar la última",
                key=f"_regla_{tipo}",
                on_change=guardar_regla,
                args=(tipo,),
            )


def config_columnas(df) -> dict:
    """Formato de fecha y hora que NO rompe el orden al hacer clic en el encabezado."""
    config = {
        "fecha": st.column_config.DateColumn("Fecha", format="DD/MM/YYYY"),
        "hora": st.column_config.TimeColumn("Hora", format="HH:mm"),
    }
    return {k: v for k, v in config.items() if k in df.columns}


def mostrar_tabla(df, severidades) -> None:
    """Tabla ordenable con cada fila coloreada según su severidad (verde/amarillo/rojo/gris)."""
    if df.empty:
        st.info("No hay filas para mostrar con este filtro.")
        return
    df = df.reset_index(drop=True)
    colores = [COLOR_SEVERIDAD.get(s, "") for s in severidades]
    estilo = df.style.apply(lambda fila: [f"background-color: {colores[fila.name]}"] * len(fila), axis=1)
    st.dataframe(estilo, column_config=config_columnas(df), width="stretch", hide_index=True)


def leyenda_colores() -> None:
    st.markdown(
        '<div class="leyenda">'
        '<span class="badge badge-ok">Verde · correcto</span>'
        '<span class="badge badge-error">Rojo · fallido</span>'
        '<span class="badge badge-aviso">Amarillo · advertencia</span>'
        '<span class="badge badge-falta">Gris · información faltante</span>'
        "</div>",
        unsafe_allow_html=True,
    )


def pagina_validacion() -> None:
    titulo_seccion("Validación", "Duplicados, fallidos, jornadas incompletas y observaciones.")

    if calcular_analisis() is None:
        estado_vacio(
            "📄", "No hay marcaciones para validar",
            "Carga un PDF en <b>Cargar PDF</b> para comenzar.",
        )
        return

    selector_reglas()
    registros, val = calcular_analisis()   # se calcula DESPUÉS del selector: ya usa la regla vigente
    r = val.resumen
    sit = r["situaciones"]

    # 1) Conciliación: ¿cada registro quedó en un solo destino?
    texto = (
        f"{r['total_registros']} marcaciones = {sit.get('En el Grid', 0)} en el Grid "
        f"+ {sit.get('Válida no elegida', 0)} válidas no elegidas "
        f"+ {sit.get('Duplicado', 0)} duplicados "
        f"+ {sit.get('No válida', 0)} no válidas (fallidas o sin dedo) "
        f"+ {sit.get('No clasificable', 0)} no clasificables."
    )
    if val.cuadra:
        st.success("Conciliación correcta: " + texto)
    else:
        st.error("La conciliación NO cuadra. " + texto)

    # 2) Tarjetas
    mostrar_tarjetas([
        ("📅", "Días con registros", str(r["dias_con_registros"]), ""),
        ("✅", "Marcaciones con resultado OK", str(r["validas"]), "ok"),
        ("❌", "Marcaciones fallidas", str(r["fallidas"]), "error"),
        ("✋", "Resultado No puso Ded", str(r["sin_dedo"]), "aviso"),
        ("🔁", "Duplicadas (copias exactas)", str(r["duplicadas"]), "aviso"),
        ("🔀", "Días con más de una válida", str(r["dias_multiples_validas"]), "aviso"),
        ("⚠️", "Jornadas incompletas", str(r["dias_incompletos"]), "neutro"),
        ("🕳️", "Días laborables sin registros", str(r["fechas_sin_registros"]), "neutro"),
        ("⏰", "Días con horario inconsistente", str(r["dias_inconsistentes"]), "aviso"),
        ("📎", "Registros no clasificables", str(r["no_clasificables"]), "aviso"),
    ])

    leyenda_colores()

    # 3) Tablas
    tab_nov, tab_dias, tab_reg = st.tabs(["Novedades", "Jornadas", "Registros clasificados"])

    with tab_nov:
        st.caption("Cada fila explica una novedad. La columna ids_registro permite ubicar la marcación en el PDF.")
        tipos = st.multiselect("Filtrar por tipo de novedad (vacío = todas)", TIPOS_NOVEDAD)
        nov = val.novedades if not tipos else val.novedades[val.novedades["tipo"].isin(tipos)]
        mostrar_tabla(nov, nov["severidad"].tolist())

    with tab_dias:
        st.caption("Una fila por fecha, con su estado y las observaciones de ese día.")
        estados = st.multiselect(
            "Filtrar por estado de la jornada (vacío = todos)",
            ["Completa", "Incompleta", "Sin marcaciones válidas", "Sin registros", "Día de descanso"],
        )
        dias = val.dias if not estados else val.dias[val.dias["estado_dia"].isin(estados)]
        mostrar_tabla(dias, dias["semaforo"].tolist())

    with tab_reg:
        st.caption("Todas las marcaciones extraídas, con su estado y su destino. Ninguna se elimina.")
        situaciones = st.multiselect(
            "Filtrar por situación (vacío = todas)", list(SEVERIDAD_SITUACION.keys())
        )
        reg = registros if not situaciones else registros[registros["situacion"].isin(situaciones)]
        reg = reg[COLUMNAS_REGISTROS_VISTA]
        mostrar_tabla(reg, reg["situacion"].map(SEVERIDAD_SITUACION).tolist())

def pagina_horas() -> None:
    titulo_seccion(
        "Tiempo adicional",
        "Tiempo transcurrido después de las 16:30, por jornada y acumulado.",
    )

    if calcular_analisis() is None:
        estado_vacio(
            "📄", "Todavía no hay marcaciones",
            "Carga un PDF en <b>Cargar PDF</b> para calcular el tiempo posterior a las 16:30.",
        )
        return

    st.info(
        "Esta página mide **solo el tiempo transcurrido después de las 16:30**. "
        "No son horas suplementarias ni extraordinarias reconocidas: eso depende de "
        "autorizaciones y reglas laborales que este sistema no conoce."
    )

    selector_reglas()                       # la regla de SALIDA cambia el resultado
    registros, val = calcular_analisis()
    horas = calcular_horas(armar_grid(registros, val), val)
    r = horas.resumen

    mostrar_tarjetas([
        ("⏱️", "Tiempo posterior acumulado (definitivo)", r["total_texto"], "ok"),
        ("✅", "Jornadas con cálculo definitivo", str(r["dias_definitivos"]), "ok"),
        ("🕓", "Definitivas con tiempo posterior", str(r["dias_definitivos_con_tiempo"]), ""),
        ("🟡", "Jornadas no definitivas", str(r["dias_no_definitivos"]), "aviso"),
        ("❔", "Jornadas sin salida válida", str(r["dias_sin_salida"]), "neutro"),
        ("📎", "Referencial (no definitivo, no sumado)", r["referencial_texto"], "aviso"),
    ])
    st.caption(
        "Solo los días con cálculo **definitivo** se suman al acumulado: tienen sus 4 marcaciones, "
        "ninguna ambigüedad y horarios coherentes. Si un día no cumple eso pero tiene salida, "
        "su tiempo aparece como referencial y no se suma. Sin salida válida no se calcula nada."
    )
    leyenda_colores()

    estados = st.multiselect(
        "Filtrar por estado del cálculo (vacío = todos)",
        ["Definitivo", "No definitivo", "Sin salida válida"],
        key="horas_filtro_estado",
    )
    dias = horas.dias if not estados else horas.dias[horas.dias["estado_calculo"].isin(estados)]
    mostrar_tabla(vista_horas(dias), dias["semaforo"].tolist())
    st.caption(
        "tiempo_posterior = MAX(0, salida − 16:30). acumulado_definitivo = suma corrida de los días "
        "definitivos hasta esa fecha. Los días sin ninguna marcación no son jornadas y no aparecen."
    )


def pagina_consulta() -> None:
    titulo_seccion("Consulta", "Búsqueda, filtros y registros originales.")

    analisis = calcular_analisis()
    if analisis is None:
        estado_vacio("📄", "Todavía no hay marcaciones",
                     "Carga un PDF en <b>Cargar PDF</b> para poder consultarlas.")
        return
    registros, val = analisis
    grid = armar_grid(registros, val)
    horas = calcular_horas(grid, val)

    # Filtro de fechas compartido por las dos pestañas
    fecha_min, fecha_max = min(registros["fecha"]), max(registros["fecha"])
    rango = st.date_input(
        "Fechas a consultar (para una sola fecha, elige el mismo día como inicio y fin)",
        value=(fecha_min, fecha_max), min_value=fecha_min, max_value=fecha_max,
        format="DD/MM/YYYY", key="consulta_fechas",
    )
    # Mientras el usuario elige, date_input devuelve una sola fecha: se trata como un día
    desde = rango[0] if len(rango) > 0 else fecha_min
    hasta = rango[1] if len(rango) > 1 else desde

    tab_jornadas, tab_registros = st.tabs(["Jornadas", "Registros originales"])

    with tab_jornadas:
        st.caption("Una fila por fecha, con sus marcaciones, el tiempo posterior y las observaciones del día.")
        col_a, col_b = st.columns([3, 2])
        with col_a:
            estados = st.multiselect(
                "Estado de la jornada (vacío = todos)",
                ["Completa", "Incompleta", "Sin marcaciones válidas", "Sin registros", "Día de descanso"],
                key="consulta_estados",
            )
        with col_b:
            solo_obs = st.checkbox("Solo jornadas con observaciones", key="consulta_solo_obs")
        jornadas = tabla_jornadas(grid, horas, desde, hasta, estados, solo_obs)
        st.caption(f"Mostrando {len(jornadas)} de {len(grid)} fechas.")
        mostrar_tabla(jornadas.drop(columns="semaforo"), jornadas["semaforo"].tolist())

    with tab_registros:
        st.caption("Las marcaciones tal como salieron del PDF, con su estado y su destino. Ninguna se elimina.")
        col_a, col_b = st.columns(2)
        with col_a:
            tipos = st.multiselect(
                "Tipo de registro (vacío = todos)", sorted(registros["tipo_original"].unique()),
                key="consulta_tipos",
            )
        with col_b:
            resultados = st.multiselect(
                "Resultado (vacío = todos)", sorted(registros["resultado"].unique()),
                key="consulta_resultados",
            )
        revision = st.radio("Revisión rápida", list(REVISIONES), horizontal=True, key="consulta_revision")
        filtrados = filtrar_registros(registros, desde, hasta, tipos, resultados, revision)
        st.caption(f"Mostrando {len(filtrados)} de {len(registros)} marcaciones.")
        filtrados = filtrados[COLUMNAS_REGISTROS_VISTA]
        mostrar_tabla(filtrados, filtrados["situacion"].map(SEVERIDAD_SITUACION).tolist())


def pagina_exportar() -> None:
    titulo_seccion("Exportar a Excel", "Descarga de resultados en formato .xlsx.")

    if calcular_analisis() is None:
        estado_vacio(
            "📄", "Todavía no hay resultados para exportar",
            "Carga un PDF en <b>Cargar PDF</b> y vuelve aquí para descargar el Excel.",
        )
        return

    # La regla primera/última cambia el Grid y el cálculo, así que se elige antes de descargar
    selector_reglas()
    registros, val = calcular_analisis()
    grid = armar_grid(registros, val)
    horas = calcular_horas(grid, val)
    legal = calcular_horas_extra(grid, val, tabla_vigencias()).dias      # cálculo legal
    liq = liquidar(legal)                                                 # liquidación mensual
    grid = anexar_a_grid(grid, legal)                                     # horas y valores en el Grid

    st.markdown("#### Contenido del archivo")
    iconos = ["🗂️", "🧾", "🔁", "❌", "⏱️", "📝", "⚖️", "💵"]
    mostrar_tarjetas([
        (icono, hoja.title(), str(filas), "")
        for icono, (hoja, filas) in zip(iconos, resumen_hojas(registros, val, grid, horas, legal, liq))
    ])
    if legal["remuneracion"].isna().all() and (legal["estado"] == EST_CALCULADO).any():
        st.warning("No hay remuneraciones registradas para este período: las hojas de horas extra y liquidación "
                   "tendrán las horas, pero no los valores. Regístralas en «Remuneraciones».")
    st.caption(
        "Cada tarjeta es una hoja del libro y muestra cuántas filas tiene. El archivo conserva todas las "
        "marcaciones originales, las celdas sin marcación quedan vacías y las reglas aplicadas se anotan "
        "al pie del Grid y de las horas."
    )

    # Origen que se anota en el Excel y nombre del archivo: el trabajador elegido o el lote
    codigo = st.session_state["trabajador"]
    incluidos = st.session_state["extraccion"].metadatos.get("archivos", [])
    if codigo != TODOS:
        nombre_pdf = ", ".join(sorted(set(registros["archivo"])))
        base = f"{codigo}_{trabajadores_disponibles().get(codigo, '')}".replace(" ", "_")
    else:
        nombre_pdf = f"{len(incluidos)} archivo(s): " + ", ".join(incluidos)
        base = f"lote_{len(trabajadores_disponibles())}_trabajadores"
    if st.session_state["anio"] is not None:
        base += "_" + describir_periodo(st.session_state["anio"], st.session_state["mes"]).replace(" ", "_")
    archivo = f"TIMEGRID_{base}_{datetime.now():%Y%m%d_%H%M}.xlsx"
    contenido = generar_excel(registros, val, grid, horas, st.session_state["reglas"], nombre_pdf,
                              legal=legal, liquidacion=liq)

    st.download_button(
        "⬇️  Descargar Excel (.xlsx)",
        data=contenido,
        file_name=archivo,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
    )


# ----------------------------------------------------------
# 5. Menú lateral y enrutamiento
# ----------------------------------------------------------
def guardar_tipos_extra() -> None:
    st.session_state["tipos_extra"] = st.session_state["_tipos_extra"]


def pagina_calendario() -> None:
    titulo_seccion(
        "Calendario",
        "Fines de semana, feriados de Ecuador, traslados y suspensiones por decreto. "
        "Define qué días cuentan para el cálculo de horas extraordinarias.",
    )
    aviso_datos_temporales("modificaciones del calendario y los ajustes manuales")
    calendario = cargar_calendario()
    for error in calendario.errores:
        st.error(f"{RUTA_CALENDARIO.name}: {error}")

    # 1) Tipos de día que cuentan para el cálculo ---------------------------------
    st.markdown("#### Días que cuentan para el cálculo de horas extraordinarias")
    st.multiselect(
        "Tipos de día incluidos",
        TIPOS_SELECCIONABLES,
        default=st.session_state["tipos_extra"],
        key="_tipos_extra",
        on_change=guardar_tipos_extra,
        help="Los días laborables (lunes a viernes) nunca se incluyen por su tipo; "
             "una fecha concreta se puede incluir o excluir abajo, en «Ajustes manuales».",
    )
    st.caption(
        "Punto de partida: los días de descanso cuentan y la «suspensión recuperable» no, porque ese "
        "tiempo se compensa con horas en otros días. Los porcentajes y criterios legales se aplican "
        "en la página Horas extraordinarias; aquí solo se elige qué días se consideran."
    )

    # 2) Calendario del período en pantalla ----------------------------------------
    ext = st.session_state.get("extraccion")
    if ext is not None and not ext.registros.empty:
        marc = filtrar_periodo(marcaciones_del_trabajador(), st.session_state["anio"], st.session_state["mes"])
        if not marc.empty:
            periodo = describir_periodo(st.session_state["anio"], st.session_state["mes"])
            st.markdown(f"#### Calendario de {periodo}")
            cal = calendario_periodo(marc["fecha"].min(), marc["fecha"].max(), calendario)
            ajustes = cargar_ajustes()
            general = ajustes[ajustes[COL_CODIGO] == ""].set_index("fecha")
            cal["incluir"] = [
                (("Sí" if general.loc[f, "incluir"] else "No") + " (ajuste manual)") if f in general.index
                else ("Sí" if t in st.session_state["tipos_extra"] else "No")
                for f, t in zip(cal["fecha"], cal["tipo_dia"])
            ]
            conteo = cal["tipo_dia"].value_counts()
            mostrar_tarjetas([
                ("📆", "Días del período", str(len(cal)), ""),
                ("💼", "Laborables", str(conteo.get("Laborable", 0)), ""),
                ("🛋️", "Fines de semana", str(conteo.get("Sábado", 0) + conteo.get("Domingo", 0)), "neutro"),
                ("🎉", "Feriados y traslados", str(sum(conteo.get(t, 0) for t in
                    ("Feriado nacional", "Feriado local", "Día trasladado oficialmente"))), "ok"),
                ("📜", "Suspensiones por decreto", str(sum(conteo.get(t, 0) for t in
                    ("Suspensión por decreto (no recuperable)", "Suspensión recuperable"))), "aviso"),
            ])
            solo_especiales = st.checkbox("Mostrar solo feriados, suspensiones y fechas trasladadas", value=True)
            vista = cal
            if solo_especiales:
                vista = cal[(cal["dia_especial"] != "") | (cal["nota_calendario"] != "")]
            vista = pd.DataFrame({
                "Fecha": vista["fecha"],
                "Día": [DIAS_SEMANA_APP[f.weekday()] for f in vista["fecha"]],
                "Tipo de día": vista["tipo_dia"],
                "Feriado o decreto": vista["dia_especial"],
                "Nota": vista["nota_calendario"],
                "Cuenta para extras": vista["incluir"],
            })
            st.dataframe(vista, hide_index=True, width="stretch",
                         column_config={"Fecha": st.column_config.DateColumn(format="DD/MM/YYYY")})

    # 3) Ajustes manuales -------------------------------------------------------------
    st.markdown("#### Ajustes manuales")
    st.caption(
        "Incluye o excluye una fecha concreta del cálculo, sin importar su tipo de día. Deja la "
        "identificación vacía para aplicarlo a todos los trabajadores, o escribe un código para uno solo. "
        f"Se guarda en datos/{RUTA_AJUSTES.name} y no se pierde al cerrar la aplicación."
    )
    codigos = [""] + list(trabajadores_disponibles())
    editados = st.data_editor(
        cargar_ajustes(),
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
        key="editor_ajustes",
        column_config={
            "fecha": st.column_config.DateColumn("Fecha", format="DD/MM/YYYY", required=True),
            COL_CODIGO: st.column_config.SelectboxColumn("Identificación (vacío = todos)", options=codigos),
            "incluir": st.column_config.CheckboxColumn("Incluir en el cálculo", default=True),
            "motivo": st.column_config.TextColumn("Motivo", help="Por ejemplo: «Trabajo autorizado por memorando 12»"),
        },
    )
    if st.button("Guardar ajustes"):
        guardar_ajustes(editados.fillna({COL_CODIGO: "", "motivo": ""}))
        st.success("Ajustes guardados.")
        st.rerun()

    # 4) Editor del calendario ------------------------------------------------------
    with st.expander(f"Feriados y suspensiones (datos/{RUTA_CALENDARIO.name})"):
        st.caption(
            "Cada fila es un día de descanso. «Fecha» es el día en que se descansa y «Fecha original», el de la "
            "conmemoración: si son distintas, el feriado fue trasladado. Los feriados cantonales vienen "
            "desactivados porque dependen del cantón donde trabaja la persona: actívalos si corresponden. "
            "Las filas «por confirmar» se calcularon con la regla de traslado y conviene verificarlas."
        )
        tabla = calendario.tabla
        editado = st.data_editor(
            tabla,
            num_rows="dynamic",
            width="stretch",
            hide_index=True,
            key="editor_calendario",
            column_config={
                "fecha": st.column_config.DateColumn("Fecha (descanso)", format="DD/MM/YYYY", required=True),
                "fecha_original": st.column_config.DateColumn("Fecha original", format="DD/MM/YYYY"),
                "nombre": st.column_config.TextColumn("Nombre", width="large"),
                "categoria": st.column_config.SelectboxColumn("Categoría", options=CATEGORIAS, required=True),
                "ambito": st.column_config.TextColumn("Ámbito"),
                "recuperable": st.column_config.CheckboxColumn("Recuperable", default=False),
                "activo": st.column_config.CheckboxColumn("Activo", default=True),
                "estado": st.column_config.SelectboxColumn("Estado", options=["verificado", "por confirmar"]),
                "fuente": st.column_config.TextColumn("Fuente", width="large"),
            },
        )
        if st.button("Guardar calendario"):
            # Antes de guardar se revisa: una fila sin fecha o sin categoría no se acepta
            texto = editado.copy()
            for col in ("fecha", "fecha_original"):
                texto[col] = texto[col].map(lambda f: f.isoformat() if hasattr(f, "isoformat") else "")
            revision = revisar_calendario(texto.fillna(""))
            if revision.errores:
                for error in revision.errores:
                    st.error(error)
            else:
                guardar_calendario(editado)
                st.success("Calendario guardado. Todas las páginas ya usan los cambios.")
                st.rerun()


def pagina_remuneraciones() -> None:
    titulo_seccion(
        "Remuneraciones",
        "Remuneración mensual de cada trabajador. Se guarda en datos/timegrid.db y se conserva "
        "al cerrar la aplicación.",
    )
    aviso_datos_temporales("remuneraciones")      # solo aparece si la app corre en un servidor temporal
    trabajadores = trabajadores_disponibles()
    resumen = resumen_actual(trabajadores)
    if resumen.empty:
        estado_vacio("💰", "Aún no hay trabajadores",
                     "Carga los PDF en «Cargar PDF»: sus trabajadores aparecerán aquí para registrar su remuneración.")
        return

    del_lote = resumen[resumen["en_lote"]]
    mostrar_tarjetas([
        ("👥", "Trabajadores del lote", str(len(del_lote)), ""),
        ("✅", "Con remuneración", str(int(del_lote["remuneracion"].notna().sum())), "ok"),
        ("⚠️", "Sin remuneración", str(int(del_lote["remuneracion"].isna().sum())),
         "aviso" if del_lote["remuneracion"].isna().any() else "neutro"),
    ])

    st.markdown("#### Remuneración vigente hoy")
    vista = pd.DataFrame({
        "Identificación": resumen[COL_CODIGO],
        "Trabajador": resumen[COL_NOMBRE],
        "Remuneración mensual (USD)": [f"{m:,.2f}" if m is not None else "— sin registrar —"
                                       for m in resumen["remuneracion"]],
        "Vigente desde": resumen["vigente_desde"],
        "Registros en el historial": resumen["registros"],
        "En el lote cargado": resumen["en_lote"].map({True: "Sí", False: "No"}),
    })
    mostrar_tabla(vista, ["verde" if m is not None else "amarillo" for m in resumen["remuneracion"]])

    # --- Registrar o actualizar ---------------------------------------------------
    st.markdown("#### Registrar o actualizar una remuneración")
    st.caption(
        "La remuneración rige desde la fecha indicada hasta que registres otra posterior. Para corregir un "
        "valor, vuelve a registrarlo con la MISMA fecha «vigente desde»: se reemplaza, no se duplica."
    )
    nombres = dict(zip(resumen[COL_CODIGO], resumen[COL_NOMBRE]))
    ext = st.session_state.get("extraccion")
    primera = None
    if ext is not None and not ext.registros.empty:
        primera = ext.registros["fecha"].min()
    with st.form("form_remuneracion", clear_on_submit=True):
        codigo = st.selectbox("Trabajador", list(nombres), format_func=lambda c: f"{nombres[c]} · {c}")
        col1, col2 = st.columns(2)
        monto = col1.number_input("Remuneración mensual (USD)", min_value=0.0, step=10.0, format="%.2f")
        desde = col2.date_input("Vigente desde", value=primera or datetime.now().date(), format="DD/MM/YYYY",
                                help="Por defecto, la primera fecha de los PDF cargados: así cubre todo el período.")
        nota = st.text_input("Nota (opcional)", placeholder="Ej.: según contrato o acción de personal")
        if st.form_submit_button("Guardar remuneración"):
            try:
                # f"{monto:.2f}": el número del formulario se pasa como texto con 2 decimales exactos
                registrar_remuneracion(codigo, nombres[codigo], f"{monto:.2f}", desde, nota)
                st.success(f"Guardado: {nombres[codigo]} · USD {monto:,.2f} desde {desde:%d/%m/%Y}.")
            except ErrorRemuneracion as e:
                st.error(str(e))

    # --- Historial ----------------------------------------------------------------
    st.markdown("#### Historial")
    h = historial()
    if h.empty:
        st.info("Todavía no hay remuneraciones registradas.")
        return
    filtro = st.selectbox("Trabajador del historial", [None] + list(nombres), key="rem_hist_trab",
                          format_func=lambda c: "Todos" if c is None else f"{nombres[c]} · {c}")
    if filtro is not None:
        h = h[h[COL_CODIGO] == filtro]
    st.dataframe(pd.DataFrame({
        "N.º": h["id"],
        "Identificación": h[COL_CODIGO],
        "Trabajador": h[COL_NOMBRE],
        "Remuneración (USD)": [f"{m:,.2f}" for m in h["monto"]],
        "Vigente desde": h["vigente_desde"],
        "Registrado el": h["registrado_en"].str.replace("T", " "),
        "Nota": h["nota"],
    }), hide_index=True, width="stretch",
        column_config={"Vigente desde": st.column_config.DateColumn(format="DD/MM/YYYY")})

    with st.expander("Eliminar un registro del historial"):
        etiquetas = {i: f"N.º {i} · {n} · USD {m:,.2f} desde {d:%d/%m/%Y}"
                     for i, n, m, d in zip(h["id"], h[COL_NOMBRE], h["monto"], h["vigente_desde"])}
        if not etiquetas:
            return
        borrar = st.selectbox("Registro", list(etiquetas), format_func=etiquetas.get, key="rem_borrar")
        seguro = st.checkbox("Confirmo que quiero eliminar este registro (no se puede deshacer)", key="rem_seguro")
        if st.button("Eliminar registro", disabled=not seguro):
            eliminar_remuneracion(borrar)
            st.success("Registro eliminado.")
            st.rerun()


def _horas(minutos) -> str:
    """Minutos -> texto en horas con 2 decimales: 135 -> '2.25'. Vacío si no hay dato."""
    return "" if minutos is None or pd.isna(minutos) else f"{int(minutos) / 60:.2f}"


def _usd2(valor) -> str:
    """Valor YA redondeado a centavos (liquidación)."""
    return "" if valor is None or pd.isna(valor) else f"{valor:,.2f}"


def _usd(valor) -> str:
    """Valor EXACTO (sin redondear), mostrado con 4 decimales: solo como referencia para auditar."""
    return "" if valor is None or pd.isna(valor) else f"{valor:,.4f}"


def pagina_horas_extra() -> None:
    titulo_seccion(
        "Horas extraordinarias",
        "Cálculo legal según el Código del Trabajo: horas suplementarias (días laborables, sobre 8 h efectivas) "
        "y extraordinarias (días de descanso).",
    )
    if calcular_analisis() is None:
        estado_vacio("⚖️", "Sin datos", "Carga los PDF en «Cargar PDF» para calcular.")
        return
    registros, val = calcular_analisis()
    grid = armar_grid(registros, val)
    resultado = calcular_horas_extra(grid, val, tabla_vigencias())
    d, r = resultado.dias, resultado.resumen
    liq = liquidar(d)                       # liquidación mensual con redondeo
    t = totales(liq)

    st.info(
        "Redondeo **diario**: el importe de cada concepto de cada día se redondea a 2 decimales (tercer decimal ≥ 5 "
        "sube; < 5 se mantiene) y el mes suma esos importes. Las horas no se redondean. "
        "Reglas y artículos: docs/reglas_horas_extra.md."
    )
    if r["sin_remuneracion"]:
        st.warning(f"{r['sin_remuneracion']} jornada(s) calculada(s) no tienen remuneración registrada para su "
                   "fecha: se muestran sus horas, pero no sus valores. Regístrala en «Remuneraciones».")
    mostrar_tarjetas([
        ("✅", "Jornadas calculadas", str(r["calculadas"]), "ok"),
        ("🔍", "Requieren revisión", str(r["revision"]), "aviso" if r["revision"] else "neutro"),
        ("⛔", "Excluidas", str(r["excluidas"]), "neutro"),
        ("🕔", "Suplementarias 50 %", f"{r['min_supl_50'] / 60:.2f} h", ""),
        ("🌙", "Suplementarias 100 %", f"{r['min_supl_100'] / 60:.2f} h", ""),
        ("📅", "Extraordinarias 100 %", f"{r['min_extra_100'] / 60:.2f} h", ""),
        ("💵", "Total liquidado (USD)", _usd2(t["total"]) or "—", ""),
    ])

    with st.expander("Parámetros legales aplicados"):
        p = resultado.parametros
        st.dataframe(pd.DataFrame([
            ("Jornada máxima diaria", f"{p.jornada_maxima_min / 60:.0f} h", "Código del Trabajo, art. 47"),
            ("Recargo suplementarias 06:00–24:00", f"{p.recargo_supl_diurno:.0%}", "Art. 55 num. 2"),
            ("Recargo suplementarias 00:00–06:00", f"{p.recargo_supl_madrugada:.0%}", "Art. 55 num. 2"),
            ("Recargo extraordinarias (descanso)", f"{p.recargo_extraordinarias:.0%}", "Art. 55 num. 4 y art. 65"),
            ("Límite de suplementarias", "4 h al día · 12 h a la semana", "Art. 55 num. 1 (se alerta; se calcula igual)"),
            ("Valor hora", f"remuneración ÷ {p.divisor_hora}", "Criterio del Ministerio del Trabajo"),
            ("Recargo nocturno 19:00–06:00", "25 % (solo se informa)", "Art. 49"),
        ], columns=["Concepto", "Valor", "Base"]), hide_index=True, width="stretch")
        st.caption("El PDF no indica si las horas suplementarias fueron autorizadas (art. 55) ni el régimen "
                   "laboral del trabajador: ambos puntos deben verificarse fuera del sistema.")

    tab_mes, tab_dias = st.tabs(["Liquidación mensual", "Por jornada"])
    with tab_dias:
        estados = st.multiselect("Filtrar por estado (vacío = todos)", [EST_CALCULADO, EST_REVISION, EST_EXCLUIDO],
                                 key="he_estados")
        solo_extras = st.checkbox("Solo jornadas con horas suplementarias o extraordinarias", key="he_solo")
        m = d if not estados else d[d["estado"].isin(estados)]
        if solo_extras:
            m = m[(m["min_supl_50"].fillna(0) + m["min_supl_100"].fillna(0) + m["min_extra_100"].fillna(0)) > 0]
        vista = pd.DataFrame({
            "Identificación": m[COL_CODIGO], "Trabajador": m[COL_NOMBRE], "Fecha": m["fecha"],
            "Tipo de día": m["tipo_dia"], "Régimen": m["regimen"], "Estado": m["estado"],
            "Horas trabajadas": m["minutos_trabajados"].map(_horas),
            "Supl. 50 % (h)": m["min_supl_50"].map(_horas),
            "Supl. 100 % (h)": m["min_supl_100"].map(_horas),
            "Extraord. 100 % (h)": m["min_extra_100"].map(_horas),
            "Remuneración": m["remuneracion"].map(lambda v: "" if v is None else f"{v:,.2f}"),
            "Valor hora": m["valor_hora"].map(_usd),
            "Supl. 50 % (USD)": m["valor_supl_50"].map(_usd2),
            "Supl. 100 % (USD)": m["valor_supl_100"].map(_usd2),
            "Extraord. 100 % (USD)": m["valor_extra_100"].map(_usd2),
            "Valor del día (USD)": m["valor_total"].map(_usd2),
            "Exacto (referencia)": m["valor_total_exacto"].map(_usd),
            "Motivo / alertas": [" | ".join(x for x in (a, b) if x) for a, b in zip(m["motivo"], m["alertas"])],
            "Base legal": m["base_legal"],
        })
        mostrar_tabla(vista, m["semaforo"].tolist())
    with tab_mes:
        if liq.empty:
            st.info("No hay jornadas calculadas en este período.")
        else:
            st.caption(
                "Cada concepto del mes es la SUMA de sus importes diarios, ya redondeados a 2 decimales; aquí no se "
                "vuelve a redondear. El total es la suma de los conceptos. Las horas se suman con sus minutos reales. "
                "«Parcial»: hay jornadas del mes en revisión que no están incluidas; "
                "«Incompleta»: faltan remuneraciones."
            )
            vista_liq = pd.DataFrame({
                "Identificación": liq[COL_CODIGO], "Trabajador": liq[COL_NOMBRE],
                "Año": liq["anio"], "Mes": liq["mes"].map(lambda x: nombre_mes(x).capitalize()),
                "Remuneración (USD)": liq["remuneracion"],
                "Jornadas calculadas": liq["jornadas_calculadas"],
                "En revisión": liq["jornadas_revision"],
                "Supl. 50 % (h)": liq["min_supl_50"].map(_horas),
                "Supl. 50 % (USD)": liq["valor_supl_50"].map(_usd2),
                "Supl. 100 % (h)": liq["min_supl_100"].map(_horas),
                "Supl. 100 % (USD)": liq["valor_supl_100"].map(_usd2),
                "Extraord. 100 % (h)": liq["min_extra_100"].map(_horas),
                "Extraord. 100 % (USD)": liq["valor_extra_100"].map(_usd2),
                "TOTAL (USD)": liq["total"].map(_usd2),
                "Estado": liq["estado_liquidacion"],
                "Observación": liq["observacion"],
            })
            color = {LIQ_COMPLETA: "verde", LIQ_PARCIAL: "amarillo", LIQ_INCOMPLETA: "gris"}
            mostrar_tabla(vista_liq, [color[e] for e in liq["estado_liquidacion"]])
            with st.expander("Referencia para auditar: suma de los importes exactos (antes del redondeo diario)"):
                st.dataframe(pd.DataFrame({
                    "Trabajador": liq[COL_NOMBRE], "Año": liq["anio"], "Mes": liq["mes"],
                    "Supl. 50 % exacto": liq["valor_supl_50_exacto"].map(_usd),
                    "Supl. 100 % exacto": liq["valor_supl_100_exacto"].map(_usd),
                    "Extraord. 100 % exacto": liq["valor_extra_100_exacto"].map(_usd),
                    "Total exacto": liq["total_exacto"].map(_usd),
                    "Total liquidado": liq["total"].map(_usd2),
                    "Diferencia por redondeo": [_usd(a - b) if a is not None and b is not None else ""
                                                for a, b in zip(liq["total"], liq["total_exacto"])],
                }), hide_index=True, width="stretch")


DIAS_SEMANA_APP = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]


PAGINAS = {
    "📊  Dashboard": pagina_dashboard,
    "📥  Cargar PDF": pagina_carga,
    "🗂️  Grid de jornadas": pagina_grid,
    "🔍  Validación": pagina_validacion,
    "⏱️  Tiempo adicional": pagina_horas,
    "📅  Calendario": pagina_calendario,
    "💰  Remuneraciones": pagina_remuneraciones,
    "⚖️  Horas extraordinarias": pagina_horas_extra,
    "🔎  Consulta": pagina_consulta,
    "📤  Exportar Excel": pagina_exportar,
}


def mostrar_menu_lateral() -> str:
    with st.sidebar:
        logo = logo_como_texto()
        marca = (f'<img class="logo-img" src="{logo}" alt="Logotipo {NOMBRE_APP}">' if logo
                 else '<div class="logo">🗓️</div>')            # sin archivo de logo: vuelve al emoji
        st.markdown(
            f'<div class="sidebar-brand">'
            f"{marca}"
            f'<div class="nombre">{NOMBRE_APP}</div>'
            f'<div class="version">v0.2 · en desarrollo</div>'
            f"</div>",
            unsafe_allow_html=True,
        )

        seleccion = st.radio(
            "Navegación",
            list(PAGINAS.keys()),
            label_visibility="collapsed",
        )

        selector_trabajador()
        selector_periodo()

        # Espacio vacío: se rellena al final, cuando ya conocemos el estado real.
        caja_estado = st.empty()

    return seleccion, caja_estado


def guardar_trabajador() -> None:
    """Copia la elección del selector a la memoria de la app (igual que guardar_regla)."""
    st.session_state["trabajador"] = st.session_state["_trabajador"]


def selector_trabajador() -> None:
    """Selector del menú lateral: todas las páginas analizan solo el trabajador elegido."""
    trabajadores = trabajadores_disponibles()
    if not trabajadores:
        return
    if st.session_state["trabajador"] not in (TODOS, *trabajadores):   # p. ej., tras cambiar el lote
        st.session_state["trabajador"] = TODOS
    opciones = [TODOS] + list(trabajadores)
    st.selectbox(
        "Trabajador",
        opciones,
        index=opciones.index(st.session_state["trabajador"]),
        format_func=lambda c: f"Todos ({len(trabajadores)})" if c == TODOS else f"{trabajadores[c]} · {c}",
        key="_trabajador",
        on_change=guardar_trabajador,
    )


def guardar_periodo() -> None:
    """Copia año y mes elegidos a la memoria. Al cambiar de año, el mes vuelve a «Todos»."""
    anio_nuevo = st.session_state["_anio"]
    if anio_nuevo != st.session_state["anio"]:
        st.session_state["mes"] = None
        st.session_state.pop("_mes", None)
    else:
        st.session_state["mes"] = st.session_state.get("_mes")
    st.session_state["anio"] = anio_nuevo


def selector_periodo() -> None:
    """
    Selectores de año y mes. Solo ofrecen los períodos que existen en los PDF del trabajador
    elegido, así nunca se puede pedir un mes vacío.
    """
    ext = st.session_state.get("extraccion")
    if ext is None or ext.registros.empty:
        return
    periodos = periodos_disponibles(marcaciones_del_trabajador())
    # Si lo guardado ya no existe (p. ej., se cambió de trabajador), se vuelve a «Todos».
    # Se borra también la clave del widget ANTES de dibujarlo, para que tome el valor nuevo.
    if st.session_state["anio"] not in (None, *periodos):
        st.session_state["anio"], st.session_state["mes"] = None, None
        st.session_state.pop("_anio", None)
        st.session_state.pop("_mes", None)
    meses = periodos.get(st.session_state["anio"], [])
    if st.session_state["mes"] not in (None, *meses):
        st.session_state["mes"] = None
        st.session_state.pop("_mes", None)

    col_anio, col_mes = st.columns(2)
    opciones_anio = [None] + list(periodos)
    col_anio.selectbox(
        "Año", opciones_anio,
        index=opciones_anio.index(st.session_state["anio"]),
        format_func=lambda a: "Todos" if a is None else str(a),
        key="_anio", on_change=guardar_periodo,
    )
    opciones_mes = [None] + meses
    col_mes.selectbox(
        "Mes", opciones_mes,
        index=opciones_mes.index(st.session_state["mes"]),
        format_func=lambda m: "Todos" if m is None else nombre_mes(m).capitalize(),
        key="_mes", on_change=guardar_periodo,
        disabled=st.session_state["anio"] is None,          # primero se elige el año
        help="Elige primero un año." if st.session_state["anio"] is None else None,
    )


def pintar_estado_lateral(caja_estado) -> None:
    """Rellena el espacio reservado con el estado actual del lote."""
    lote = st.session_state["lote"]
    if lote:
        incluidos = sum(a.utilizable for a in lote)
        periodo = describir_periodo(st.session_state["anio"], st.session_state["mes"])
        estado = (f"<b>Lote cargado:</b><br>{len(lote)} archivo(s) · {incluidos} incluido(s)<br>"
                  f"{len(trabajadores_disponibles())} trabajador(es)<br>"
                  f"<b>Período:</b> {html.escape(periodo)}")
    else:
        estado = "<b>Sin archivos cargados</b>"
    caja_estado.markdown(
        f'<div class="sidebar-estado">{estado}</div>',
        unsafe_allow_html=True,
    )


# ----------------------------------------------------------
# 6. Ejecución
# ----------------------------------------------------------
cargar_css()
preparar_lote()                    # antes del menú: el selector de trabajador necesita el lote
pagina_elegida, caja_estado = mostrar_menu_lateral()
mostrar_encabezado()
PAGINAS[pagina_elegida]()          # la página puede actualizar session_state
pintar_estado_lateral(caja_estado)