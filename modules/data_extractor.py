"""
Extractor de marcaciones.

Responsabilidad ÚNICA: convertir las líneas de texto del PDF en registros
estructurados (un registro por marcación), SIN eliminar, corregir ni elegir nada.
La limpieza, los duplicados y la validación se hacen en otros módulos (data_cleaner.py y validation.py).

Principio de trazabilidad: cada línea del PDF termina en UNO de tres lugares:
    1. registros       -> marcación reconocida
    2. ignoradas       -> texto que sabemos que no es marcación (encabezados, nº de página)
    3. no_reconocidas  -> texto que parece dato pero no pudimos interpretar
Por eso:  total de líneas = registros + ignoradas + no_reconocidas  (la "conciliación").
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time

import pandas as pd

from modules.config import TIPOS_REGISTRO

# ----------------------------------------------------------
# Constantes
# ----------------------------------------------------------
MESES = {
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12,
}

# Resultado tal como aparece en el PDF (en minúsculas) -> nombre normalizado
RESULTADOS_CONOCIDOS = {
    "ok": "OK",
    "fallido": "Fallido",
    "no puso ded": "No puso Ded",
}

# Evento que usará el Grid cuando el tipo no es una de las 4 marcaciones de jornada
EVENTO_OTRO = "OTRO"

# Código que reciben las marcaciones que aparecen ANTES de cualquier línea de empleado.
# No se inventa un trabajador: quedan agrupadas aparte y se señalan para revisión.
CODIGO_SIN_IDENTIFICAR = "SIN-CODIGO"
NOMBRE_SIN_IDENTIFICAR = "(sin identificar)"

# "02-ene-2024  7:51   172.20.20.41   INGRESO   OK"
#  dia  mes  año   hora        equipo (IP)      tipo     resultado (lo que sobre)
PATRON_REGISTRO = re.compile(
    r"^(?P<dia>\d{1,2})-(?P<mes>[^\W\d_]{3,4})-(?P<anio>\d{4})\s+"
    r"(?P<hora>\d{1,2}):(?P<minuto>\d{2})(?::(?P<segundo>\d{2}))?\s+"
    r"(?P<equipo>\d{1,3}(?:\.\d{1,3}){3})\s+"
    r"(?P<tipo>\S+)\s+"
    r"(?P<resultado>.+?)\s*$"
)

# Una línea que EMPIEZA como fecha se considera candidata a marcación.
PATRON_INICIO_FECHA = re.compile(r"^\d{1,2}-[^\W\d_]{3,4}-\d{4}\b")

# Líneas conocidas que NO son marcaciones (se cuentan, no se pierden en silencio)
PATRON_NUMERO_PAGINA = re.compile(r"^\d{1,4}$")
PATRON_EMPLEADO = re.compile(r"^(?P<codigo>\d{2,})\s+(?P<nombre>\D.*)$")
PATRON_CABECERA = re.compile(r"^(?P<campo>EMPRESA|LOCALIDAD|AGENCIA)\s*:\s*(?P<valor>.*)$", re.IGNORECASE)
PATRONES_ENCABEZADO = [
    re.compile(r"^REPORTE GENERAL MARCACIONES$", re.IGNORECASE),
    re.compile(r"^MINISTERIO\b", re.IGNORECASE),
    re.compile(r"^Y OBRAS P[UÚ]BLICAS$", re.IGNORECASE),
    re.compile(r"^[^\W\d_]+\s+\d{1,2},\s+\d{4}$"),            # "mayo 07, 2025"
    re.compile(r"^Fecha\s+Marcaci[oó]n\b", re.IGNORECASE),    # fila de títulos de columnas
]

COLUMNAS_REGISTROS = [
    "id_registro", "codigo_empleado", "nombre_empleado", "empleado",
    "pagina", "linea", "fecha", "hora", "fecha_hora",
    "equipo", "tipo_original", "evento", "resultado", "resultado_cat", "es_ok",
    "texto_original",
]
COLUMNAS_LINEAS = ["pagina", "linea", "texto", "motivo"]


# ----------------------------------------------------------
# Resultado
# ----------------------------------------------------------
@dataclass
class ResultadoExtraccion:
    registros: pd.DataFrame
    no_reconocidas: pd.DataFrame
    ignoradas: pd.DataFrame
    metadatos: dict = field(default_factory=dict)
    total_lineas: int = 0

    @property
    def num_registros(self) -> int:
        return len(self.registros)

    @property
    def num_no_reconocidas(self) -> int:
        return len(self.no_reconocidas)

    @property
    def num_ignoradas(self) -> int:
        return len(self.ignoradas)

    @property
    def cuadra(self) -> bool:
        """True si ninguna línea del PDF se perdió."""
        return self.total_lineas == self.num_registros + self.num_ignoradas + self.num_no_reconocidas

    def conteo(self, columna: str) -> dict:
        if self.registros.empty:
            return {}
        return self.registros[columna].value_counts().to_dict()


# ----------------------------------------------------------
# Funciones
# ----------------------------------------------------------
def normalizar_resultado(texto: str) -> str:
    """'OK' | 'Fallido' | 'No puso Ded' | 'Otro' (el texto original se conserva aparte)."""
    clave = " ".join(texto.split()).casefold()
    return RESULTADOS_CONOCIDOS.get(clave, "Otro")


def _interpretar_registro(texto: str):
    """
    Intenta convertir una línea en un dict de marcación.
    Devuelve (dict, None) si funcionó, o (None, motivo) si no.
    """
    m = PATRON_REGISTRO.match(texto)
    if not m:
        return None, "Empieza como fecha pero no tiene el formato esperado (fecha hora equipo tipo resultado)"

    mes = MESES.get(m["mes"].casefold())
    if mes is None:
        return None, f"Mes no reconocido: '{m['mes']}'"

    try:
        fecha = date(int(m["anio"]), mes, int(m["dia"]))
    except ValueError:
        return None, "Fecha inválida (no existe en el calendario)"

    try:
        hora = time(int(m["hora"]), int(m["minuto"]), int(m["segundo"] or 0))
    except ValueError:
        return None, "Hora inválida"

    tipo = m["tipo"].upper()
    resultado = " ".join(m["resultado"].split())
    return {
        "fecha": fecha,
        "hora": hora,
        "fecha_hora": datetime.combine(fecha, hora),
        "equipo": m["equipo"],
        "tipo_original": tipo,
        "evento": TIPOS_REGISTRO.get(tipo, EVENTO_OTRO),
        "resultado": resultado,
        "resultado_cat": normalizar_resultado(resultado),
        "es_ok": normalizar_resultado(resultado) == "OK",
    }, None


def extraer_desde_lineas(lineas: list) -> ResultadoExtraccion:
    """
    Núcleo del extractor. Recibe [(pagina, nº de línea, texto), ...].
    Está separado de extraer_marcaciones() para poder probarlo sin un PDF.
    """
    registros, ignoradas, no_reconocidas = [], [], []
    # empleados:            textos "código nombre" (se conserva por compatibilidad)
    # codigos:              {código: nombre}  -> la identificación es el CÓDIGO, no el nombre
    # conflictos_codigo:    mismo código con nombres distintos (debe revisarse a mano)
    metadatos = {"empleados": [], "codigos": {}, "conflictos_codigo": []}
    codigo_actual, nombre_actual = CODIGO_SIN_IDENTIFICAR, NOMBRE_SIN_IDENTIFICAR
    empleado_actual = NOMBRE_SIN_IDENTIFICAR

    for pagina, n_linea, texto in lineas:
        texto = texto.strip()

        # 1) ¿Parece una marcación?
        if PATRON_INICIO_FECHA.match(texto):
            datos, motivo = _interpretar_registro(texto)
            if datos is None:
                no_reconocidas.append((pagina, n_linea, texto, motivo))
            else:
                datos.update({
                    "id_registro": len(registros) + 1,
                    "codigo_empleado": codigo_actual,
                    "nombre_empleado": nombre_actual,
                    "empleado": empleado_actual,
                    "pagina": pagina,
                    "linea": n_linea,
                    "texto_original": texto,
                })
                registros.append(datos)
            continue

        # 2) Líneas conocidas que no son marcaciones
        m = PATRON_EMPLEADO.match(texto)
        if m:
            codigo_actual = m["codigo"]
            nombre_actual = " ".join(m["nombre"].split())
            empleado_actual = f"{codigo_actual} {nombre_actual}"
            if empleado_actual not in metadatos["empleados"]:
                metadatos["empleados"].append(empleado_actual)
            anterior = metadatos["codigos"].setdefault(codigo_actual, nombre_actual)
            if anterior != nombre_actual:
                metadatos["conflictos_codigo"].append(
                    f"Código {codigo_actual}: '{anterior}' y '{nombre_actual}' (página {pagina})")
            ignoradas.append((pagina, n_linea, texto, "Datos del empleado (guardados como metadato)"))
            continue

        m = PATRON_CABECERA.match(texto)
        if m:
            metadatos.setdefault(m["campo"].capitalize(), m["valor"].strip())
            ignoradas.append((pagina, n_linea, texto, "Datos de cabecera (guardados como metadato)"))
            continue

        if PATRON_NUMERO_PAGINA.match(texto):
            ignoradas.append((pagina, n_linea, texto, "Número de página"))
            continue

        if any(p.match(texto) for p in PATRONES_ENCABEZADO):
            ignoradas.append((pagina, n_linea, texto, "Encabezado del reporte"))
            continue

        # 3) Cualquier otra cosa NO se descarta: queda a la vista
        no_reconocidas.append((pagina, n_linea, texto, "Línea no reconocida"))

    return ResultadoExtraccion(
        registros=pd.DataFrame(registros, columns=COLUMNAS_REGISTROS),
        no_reconocidas=pd.DataFrame(no_reconocidas, columns=COLUMNAS_LINEAS),
        ignoradas=pd.DataFrame(ignoradas, columns=COLUMNAS_LINEAS),
        metadatos=metadatos,
        total_lineas=len(lineas),
    )


def extraer_marcaciones(resultado_pdf) -> ResultadoExtraccion:
    """Toma el resultado del lector de PDF y extrae las marcaciones."""
    from modules.pdf_reader import obtener_lineas  # import aquí: así el núcleo se prueba sin PyMuPDF
    return extraer_desde_lineas(obtener_lineas(resultado_pdf))