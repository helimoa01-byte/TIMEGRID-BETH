"""
Carga múltiple de PDF.

Responsabilidad: procesar VARIOS reportes PDF, cada uno de forma independiente, revisar
que el lote tenga sentido y juntar todas las marcaciones en una sola tabla.

    archivo 1 ──► leer_pdf ──► extraer ──┐
    archivo 2 ──► leer_pdf ──► extraer ──┼──► revisar_lote (avisos) ──► combinar ──► una extracción
    ...                                  │
    archivo n ──► leer_pdf ──► extraer ──┘

Principios:
    - Cada PDF se procesa SOLO: un archivo dañado no impide procesar los demás.
    - Al juntar, cada marcación conserva de qué archivo viene (columna `archivo`) y cuál era su
      número dentro de ese archivo (`id_en_archivo`). El `id_registro` se renumera 1..n para que
      siga siendo único en todo el lote.
    - Nada se descarta en silencio: archivos repetidos, PDF sin trabajador o con varios
      trabajadores, o un mismo código en dos archivos, quedan como avisos visibles.
No usa Streamlit: recibe bytes y devuelve datos, así se puede probar sin la interfaz.
"""

import hashlib
from dataclasses import dataclass, field

import pandas as pd

from modules.config import COL_CODIGO, MAX_ARCHIVOS, MIN_ARCHIVOS
from modules.data_extractor import CODIGO_SIN_IDENTIFICAR, ResultadoExtraccion, extraer_marcaciones
from modules.pdf_reader import ResultadoPDF, leer_pdf

# Nivel de cada mensaje de la revisión del lote (la interfaz elige el color con esto)
NIVEL_ERROR = "error"          # impide procesar el lote o un archivo
NIVEL_AVISO = "aviso"          # se procesa, pero el usuario debe revisarlo
NIVEL_INFO = "info"            # solo informativo


@dataclass
class ArchivoProcesado:
    """Resultado de procesar UN archivo PDF del lote."""
    nombre: str
    tamano: int                         # bytes
    huella: str                         # SHA-256 del contenido: identifica archivos idénticos
    lectura: ResultadoPDF
    extraccion: ResultadoExtraccion | None = None
    repetido_de: str | None = None      # si es idéntico a otro archivo del lote, el nombre de ese otro

    @property
    def codigos(self) -> list[str]:
        """Códigos de trabajador encontrados en el archivo (lo esperado es exactamente uno)."""
        if self.extraccion is None or self.extraccion.registros.empty:
            return []
        return sorted(self.extraccion.registros[COL_CODIGO].unique())

    @property
    def num_marcaciones(self) -> int:
        return 0 if self.extraccion is None else self.extraccion.num_registros

    @property
    def utilizable(self) -> bool:
        """¿Sus marcaciones entran al análisis conjunto?"""
        return self.repetido_de is None and self.num_marcaciones > 0

    @property
    def estado(self) -> str:
        """Texto corto para la tabla de archivos."""
        if not self.lectura.exitoso:
            return "No se pudo leer"
        if self.repetido_de:
            return "Repetido (se ignora)"
        if self.lectura.necesita_ocr:
            return "Requiere OCR"
        if self.num_marcaciones == 0:
            return "Sin marcaciones"
        if len(self.codigos) != 1:
            return "Revisar trabajador"
        return "Correcto"


def huella(pdf_bytes: bytes) -> str:
    """Huella digital del archivo: dos archivos con la misma huella tienen el mismo contenido."""
    return hashlib.sha256(pdf_bytes).hexdigest()


def procesar_archivo(nombre: str, pdf_bytes: bytes) -> ArchivoProcesado:
    """Lee y extrae UN PDF. Nunca lanza excepciones: los problemas quedan en el resultado."""
    lectura = leer_pdf(pdf_bytes)
    archivo = ArchivoProcesado(nombre, len(pdf_bytes), huella(pdf_bytes), lectura)
    # Igual que antes con un solo PDF: si hay páginas escaneadas no se extrae (faltaría información)
    if lectura.exitoso and not lectura.necesita_ocr:
        archivo.extraccion = extraer_marcaciones(lectura)
    return archivo


def marcar_repetidos(archivos: list[ArchivoProcesado]) -> None:
    """Si el mismo contenido se subió dos veces (aunque con otro nombre), solo cuenta el primero."""
    vistos: dict[str, str] = {}
    for a in archivos:
        if a.huella in vistos:
            a.repetido_de = vistos[a.huella]
        else:
            vistos[a.huella] = a.nombre


def revisar_lote(archivos: list[ArchivoProcesado]) -> list[tuple[str, str]]:
    """
    Revisa el lote completo y devuelve mensajes (nivel, texto), del más grave al menos grave.
    No modifica los archivos (salvo lo que ya marcó `marcar_repetidos`).
    """
    msgs: list[tuple[str, str]] = []
    n = len(archivos)

    # 1) Cantidad de archivos
    if n > MAX_ARCHIVOS:
        msgs.append((NIVEL_ERROR, f"Se seleccionaron {n} archivos; el máximo es {MAX_ARCHIVOS}. "
                                  "Quita los sobrantes para procesar el lote."))
    elif 0 < n < MIN_ARCHIVOS:
        msgs.append((NIVEL_INFO, f"Se cargaron {n} archivo(s). El lote habitual es de {MIN_ARCHIVOS} a "
                                 f"{MAX_ARCHIVOS}; se procesan igualmente."))

    # 2) Problemas de cada archivo
    for a in archivos:
        if not a.lectura.exitoso:
            msgs.append((NIVEL_ERROR, f"{a.nombre}: no se pudo leer. {a.lectura.error}"))
        elif a.repetido_de:
            msgs.append((NIVEL_AVISO, f"{a.nombre}: es idéntico a {a.repetido_de}; se ignora para no contar "
                                      "dos veces las mismas marcaciones."))
        elif a.lectura.necesita_ocr:
            msgs.append((NIVEL_ERROR, f"{a.nombre}: las páginas {a.lectura.paginas_ocr} son imágenes "
                                      "escaneadas; se necesita OCR. El archivo no se incluye."))
        elif a.num_marcaciones == 0:
            msgs.append((NIVEL_AVISO, f"{a.nombre}: no contiene marcaciones reconocibles."))
        else:
            if len(a.codigos) > 1:
                msgs.append((NIVEL_AVISO, f"{a.nombre}: contiene {len(a.codigos)} trabajadores "
                                          f"({', '.join(a.extraccion.metadatos['empleados'])}). Se esperaba uno; "
                                          "sus marcaciones se separan igualmente por código."))
            if CODIGO_SIN_IDENTIFICAR in a.codigos:
                msgs.append((NIVEL_AVISO, f"{a.nombre}: hay marcaciones antes de la línea del trabajador; "
                                          f"quedan bajo el código {CODIGO_SIN_IDENTIFICAR} para revisión."))
            for c in a.extraccion.metadatos.get("conflictos_codigo", []):
                msgs.append((NIVEL_AVISO, f"{a.nombre}: mismo código con nombres distintos. {c}"))
            if a.extraccion.num_no_reconocidas:
                msgs.append((NIVEL_AVISO, f"{a.nombre}: {a.extraccion.num_no_reconocidas} línea(s) no reconocidas "
                                          "(se conservan para revisión)."))

    # 3) Un mismo trabajador en dos archivos DISTINTOS
    por_codigo: dict[str, list[str]] = {}
    for a in archivos:
        if a.utilizable:
            for c in a.codigos:
                por_codigo.setdefault(c, []).append(a.nombre)
    for codigo, nombres in por_codigo.items():
        if len(nombres) > 1 and codigo != CODIGO_SIN_IDENTIFICAR:
            msgs.append((NIVEL_AVISO, f"El código {codigo} aparece en {len(nombres)} archivos ({', '.join(nombres)}). "
                                      "Se tratan como el MISMO trabajador: sus marcaciones se juntan y las "
                                      "copias exactas se marcarán como duplicadas."))

    orden = {NIVEL_ERROR: 0, NIVEL_AVISO: 1, NIVEL_INFO: 2}
    return sorted(msgs, key=lambda m: orden[m[0]])


def lote_bloqueado(mensajes: list[tuple[str, str]]) -> bool:
    """Solo un exceso de archivos impide procesar el lote; los demás errores excluyen un archivo."""
    return any(nivel == NIVEL_ERROR and "el máximo es" in texto for nivel, texto in mensajes)


def combinar(archivos: list[ArchivoProcesado]) -> ResultadoExtraccion | None:
    """
    Junta las extracciones de los archivos utilizables en UNA sola extracción.
    Devuelve None si ningún archivo aporta marcaciones.
    """
    usables = [a for a in archivos if a.utilizable]
    if not usables:
        return None

    registros, ignoradas, no_reconocidas = [], [], []
    metadatos = {"empleados": [], "codigos": {}, "conflictos_codigo": [], "archivos": []}
    total_lineas = 0
    for a in usables:
        ext = a.extraccion
        r = ext.registros.copy()
        r.insert(1, "archivo", a.nombre)
        r.insert(2, "id_en_archivo", r["id_registro"])
        registros.append(r)
        ignoradas.append(ext.ignoradas.assign(archivo=a.nombre))
        no_reconocidas.append(ext.no_reconocidas.assign(archivo=a.nombre))
        total_lineas += ext.total_lineas
        metadatos["archivos"].append(a.nombre)
        for e in ext.metadatos.get("empleados", []):
            if e not in metadatos["empleados"]:
                metadatos["empleados"].append(e)
        for codigo, nombre in ext.metadatos.get("codigos", {}).items():
            anterior = metadatos["codigos"].setdefault(codigo, nombre)
            if anterior != nombre:
                metadatos["conflictos_codigo"].append(f"Código {codigo}: '{anterior}' y '{nombre}' ({a.nombre})")
        metadatos["conflictos_codigo"].extend(ext.metadatos.get("conflictos_codigo", []))

    todos = pd.concat(registros, ignore_index=True)
    # id_registro nuevo, único en TODO el lote: 1, 2, 3, ... en el orden de los archivos
    todos["id_registro"] = range(1, len(todos) + 1)

    combinado = ResultadoExtraccion(
        registros=todos,
        no_reconocidas=pd.concat(no_reconocidas, ignore_index=True),
        ignoradas=pd.concat(ignoradas, ignore_index=True),
        metadatos=metadatos,
        total_lineas=total_lineas,
    )
    if not combinado.cuadra:   # red de seguridad: juntar no puede perder ni inventar líneas
        raise RuntimeError("Al juntar los archivos no cuadra el número de líneas.")
    return combinado


def tabla_archivos(archivos: list[ArchivoProcesado]) -> pd.DataFrame:
    """Resumen de una fila por archivo, para mostrarlo en pantalla."""
    filas = []
    for a in archivos:
        ext = a.extraccion
        fechas = None if ext is None or ext.registros.empty else ext.registros["fecha"]
        filas.append({
            "Archivo": a.nombre,
            "Identificación": ", ".join(a.codigos) or "—",
            "Trabajador": ", ".join(ext.metadatos["codigos"].get(c, "") for c in a.codigos) if ext else "—",
            "Páginas": a.lectura.num_paginas,
            "Marcaciones": a.num_marcaciones,
            "Desde": None if fechas is None else fechas.min(),
            "Hasta": None if fechas is None else fechas.max(),
            "Meses": 0 if fechas is None else len({(f.year, f.month) for f in fechas}),
            "Estado": a.estado,
        })
    return pd.DataFrame(filas)
