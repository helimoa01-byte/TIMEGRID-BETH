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
from pathlib import Path

import streamlit as st
from PIL import Image
from st_aggrid import AgGrid, GridOptionsBuilder, JsCode

from modules.config import (
    COLOR_SEVERIDAD, ICONO_PESTANA, LOGO_WEB, NOMBRE_APP, REGLA_POR_EVENTO, SUBTITULO, TIPOS_REGISTRO,
)
from modules.data_cleaner import limpiar
from modules.validation import TIPOS_NOVEDAD, validar
from modules.pdf_reader import leer_pdf
from modules.data_extractor import extraer_marcaciones
from modules.grid_builder import EVENTOS, construir_grid, detalle_jornada, vista_grid
from modules.overtime import calcular_horas, vista_horas
from modules.charts import grafico_distribucion, grafico_novedades, grafico_tiempo_posterior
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
def procesar_pdf(pdf_bytes: bytes):
    """Lee el PDF una sola vez. Si los bytes no cambian, Streamlit reutiliza el resultado."""
    return leer_pdf(pdf_bytes)

@st.cache_data(show_spinner=False)
def procesar_extraccion(pdf_bytes: bytes):
    """Extrae las marcaciones una sola vez por PDF (reutiliza la lectura ya cacheada)."""
    return extraer_marcaciones(procesar_pdf(pdf_bytes))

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
if "pdf_bytes" not in st.session_state:
    st.session_state["pdf_bytes"] = None
    st.session_state["pdf_nombre"] = None
    st.session_state["resultado_pdf"] = None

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
        if st.session_state["pdf_bytes"] is None:
            estado_vacio("📄", "Aún no hay un PDF cargado",
                         "Ve a <b>Cargar PDF</b> en el menú lateral para comenzar.")
        else:
            estado_vacio("🔍", "El PDF no contiene marcaciones",
                         "Revisa la página <b>Cargar PDF</b> para ver qué se pudo leer.")
        return

    registros, val = analisis
    horas = calcular_horas(construir_grid(registros, val), val)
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
    if len(empleados) > 1:
        st.warning("El PDF contiene más de un empleado. Revisa antes de continuar: " + "; ".join(empleados))

    # 2) Tarjetas
    resultados = ext.conteo("resultado_cat")
    eventos = ext.conteo("evento")
    mostrar_tarjetas([
        ("👤", "Empleado", html.escape(empleados[0]) if empleados else "No identificado", ""),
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
        "Selecciona el reporte de marcaciones desde tu equipo.",
    )

    archivo = st.file_uploader(
        "Reporte de marcaciones (PDF)",
        type=["pdf"],
        help="Reporte general de marcaciones exportado del sistema de asistencia.",
    )

    if archivo is not None:
        # Archivo nuevo (o el mismo, tras re-ejecutar): se guarda en la memoria de la app.
        pdf_bytes, nombre = archivo.getvalue(), archivo.name
        st.session_state["pdf_bytes"] = pdf_bytes
        st.session_state["pdf_nombre"] = nombre

    elif st.session_state["pdf_bytes"] is not None:
        # El cuadro de carga está vacío pero hay un PDF en memoria (por ejemplo, al volver
        # a esta página desde otra). Se conserva para no perder el trabajo.
        pdf_bytes = st.session_state["pdf_bytes"]
        nombre = st.session_state["pdf_nombre"]
        st.info(
            f"Se mantiene en memoria: **{nombre}**. Puedes seguir trabajando con él "
            "o cargar otro archivo."
        )
        if st.button("Quitar archivo de la memoria"):
            st.session_state["pdf_bytes"] = None
            st.session_state["pdf_nombre"] = None
            st.session_state["resultado_pdf"] = None
            st.session_state["extraccion"] = None
            st.rerun()

    else:
        estado_vacio(
            "📥", "Ningún archivo seleccionado",
            "Arrastra un PDF al recuadro de arriba o usa el botón de búsqueda.",
        )
        return

    # Procesamiento automático
    with st.spinner("Leyendo el PDF..."):
        resultado = procesar_pdf(pdf_bytes)
    st.session_state["resultado_pdf"] = resultado

    mostrar_resultado_lectura(nombre, pdf_bytes, resultado)

    # Extracción de marcaciones
    if resultado.exitoso and not resultado.necesita_ocr:
        with st.spinner("Extrayendo marcaciones..."):
            extraccion = procesar_extraccion(pdf_bytes)
        st.session_state["extraccion"] = extraccion
        mostrar_resultado_extraccion(extraccion)
    else:
        st.session_state["extraccion"] = None

def pagina_pendiente(titulo: str, descripcion: str, icono: str, etapa: str) -> None:
    titulo_seccion(titulo, descripcion)
    estado_vacio(
        icono, "Sección en construcción",
        f"Esta función se activará en la <b>{etapa}</b>.",
    )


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
    gb.configure_column("Fecha", valueFormatter=fecha_dd_mm_aaaa, minWidth=115, pinned="left")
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
    titulo_seccion("Grid de jornadas", "Una fila por fecha con las cuatro marcaciones.")

    if calcular_analisis() is None:
        estado_vacio(
            "📄", "Todavía no hay marcaciones",
            "Carga un PDF en <b>Cargar PDF</b> para construir el Grid.",
        )
        return

    selector_reglas()
    registros, val = calcular_analisis()      # después del selector: ya usa la regla vigente
    grid = construir_grid(registros, val)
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
        ["Completa", "Incompleta", "Sin marcaciones válidas", "Sin registros"],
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
    dias_por_fecha = dict(zip(mostrado["fecha"], mostrado["dia"]))
    fecha = st.selectbox(
        "Fecha a consultar (puedes escribir para buscar)",
        options=list(dias_por_fecha.keys()),
        index=None,
        placeholder="Elige una fecha",
        format_func=lambda f: f"{f:%d/%m/%Y} · {dias_por_fecha[f]}",
        key="grid_fecha_detalle",
    )
    if fecha is None:
        return

    fila = grid[grid["fecha"] == fecha].iloc[0]
    st.markdown(f"**{fecha:%d/%m/%Y} · {fila['dia']}** — {fila['estado_dia']}")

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

    detalle = detalle_jornada(registros, fecha)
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
    "id_registro", "fecha", "hora", "equipo", "tipo_original", "resultado",
    "estado", "situacion", "id_original", "pagina", "linea",
]


def calcular_analisis():
    """Aplica limpieza y validación a la extracción actual. Devuelve (registros, validación) o None."""
    ext = st.session_state.get("extraccion")
    if ext is None or ext.registros.empty:
        return None
    reglas = st.session_state["reglas"]
    registros = limpiar(ext.registros, reglas)
    return registros, validar(registros, reglas)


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
            ["Completa", "Incompleta", "Sin marcaciones válidas", "Sin registros"],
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
    horas = calcular_horas(construir_grid(registros, val), val)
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
    grid = construir_grid(registros, val)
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
                ["Completa", "Incompleta", "Sin marcaciones válidas", "Sin registros"],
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
    grid = construir_grid(registros, val)
    horas = calcular_horas(grid, val)

    st.markdown("#### Contenido del archivo")
    iconos = ["🗂️", "🧾", "🔁", "❌", "⏱️", "📝"]
    mostrar_tarjetas([
        (icono, hoja.title(), str(filas), "")
        for icono, (hoja, filas) in zip(iconos, resumen_hojas(registros, val, grid, horas))
    ])
    st.caption(
        "Cada tarjeta es una hoja del libro y muestra cuántas filas tiene. El archivo conserva todas las "
        "marcaciones originales, las celdas sin marcación quedan vacías y las reglas aplicadas se anotan "
        "al pie del Grid y de las horas."
    )

    nombre_pdf = st.session_state["pdf_nombre"] or ""
    base = Path(nombre_pdf).stem.replace(" ", "_") or "marcaciones"
    archivo = f"TIMEGRID_{base}_{datetime.now():%Y%m%d_%H%M}.xlsx"
    contenido = generar_excel(registros, val, grid, horas, st.session_state["reglas"], nombre_pdf)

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
PAGINAS = {
    "📊  Dashboard": pagina_dashboard,
    "📥  Cargar PDF": pagina_carga,
    "🗂️  Grid de jornadas": pagina_grid,
    "🔍  Validación": pagina_validacion,
    "⏱️  Tiempo adicional": pagina_horas,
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
            f'<div class="version">v0.1 · en desarrollo</div>'
            f"</div>",
            unsafe_allow_html=True,
        )

        seleccion = st.radio(
            "Navegación",
            list(PAGINAS.keys()),
            label_visibility="collapsed",
        )

        # Espacio vacío: se rellena al final, cuando ya conocemos el estado real.
        caja_estado = st.empty()

    return seleccion, caja_estado


def pintar_estado_lateral(caja_estado) -> None:
    """Rellena el espacio reservado con el estado actual del archivo."""
    nombre = st.session_state["pdf_nombre"]
    if nombre:
        estado = f"<b>Archivo cargado:</b><br>{html.escape(nombre)}"
    else:
        estado = "<b>Sin archivo cargado</b>"
    caja_estado.markdown(
        f'<div class="sidebar-estado">{estado}</div>',
        unsafe_allow_html=True,
    )


# ----------------------------------------------------------
# 6. Ejecución
# ----------------------------------------------------------
cargar_css()
pagina_elegida, caja_estado = mostrar_menu_lateral()
mostrar_encabezado()
PAGINAS[pagina_elegida]()          # la página puede actualizar session_state
pintar_estado_lateral(caja_estado)