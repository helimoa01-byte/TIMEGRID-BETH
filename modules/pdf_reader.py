"""
Lector de PDF (Etapa 4).

Responsabilidad ÚNICA: abrir el PDF y devolver el texto de cada página.
No interpreta marcaciones: eso es trabajo de data_extractor.py.
"""

from dataclasses import dataclass, field

import pymupdf  # PyMuPDF (la forma moderna de importarlo; antes era "import fitz")

# Una página con menos caracteres que esto se considera "sin texto".
MIN_CARACTERES_PAGINA = 20


@dataclass
class PaginaPDF:
    """Contenido de una página del PDF."""
    numero: int          # empieza en 1, igual que en el visor de PDF
    texto: str
    num_imagenes: int

    @property
    def tiene_texto(self) -> bool:
        return len(self.texto.strip()) >= MIN_CARACTERES_PAGINA

    @property
    def requiere_ocr(self) -> bool:
        """Sin texto pero con imágenes: casi seguro una página escaneada."""
        return (not self.tiene_texto) and self.num_imagenes > 0


@dataclass
class ResultadoPDF:
    """Resultado completo de leer un PDF."""
    paginas: list[PaginaPDF] = field(default_factory=list)
    error: str | None = None                       # error fatal (no se pudo leer)
    errores_pagina: list[str] = field(default_factory=list)  # páginas con fallo

    @property
    def exitoso(self) -> bool:
        return self.error is None and len(self.paginas) > 0

    @property
    def num_paginas(self) -> int:
        return len(self.paginas)

    @property
    def paginas_con_texto(self) -> list[int]:
        return [p.numero for p in self.paginas if p.tiene_texto]

    @property
    def paginas_ocr(self) -> list[int]:
        return [p.numero for p in self.paginas if p.requiere_ocr]

    @property
    def paginas_vacias(self) -> list[int]:
        """Sin texto y sin imágenes: páginas en blanco."""
        return [p.numero for p in self.paginas
                if not p.tiene_texto and not p.requiere_ocr]

    @property
    def necesita_ocr(self) -> bool:
        return len(self.paginas_ocr) > 0


def leer_pdf(pdf_bytes: bytes) -> ResultadoPDF:
    """
    Lee TODAS las páginas de un PDF a partir de sus bytes.
    Nunca lanza excepciones hacia afuera: los problemas quedan en el resultado.
    """
    resultado = ResultadoPDF()

    # 1) Abrir el documento
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as e:
        resultado.error = f"No se pudo abrir el archivo como PDF: {e}"
        return resultado

    try:
        if doc.needs_pass:
            resultado.error = "El PDF está protegido con contraseña."
            return resultado

        if doc.page_count == 0:
            resultado.error = "El PDF no contiene páginas."
            return resultado

        # 2) Recorrer todas las páginas
        for numero, pagina in enumerate(doc, start=1):
            try:
                # sort=True ordena el texto en orden de lectura (arriba→abajo, izq→der)
                texto = pagina.get_text("text", sort=True)
                num_imagenes = len(pagina.get_images(full=True))
            except Exception as e:
                # No se descarta en silencio: se registra el fallo.
                resultado.errores_pagina.append(f"Página {numero}: {e}")
                texto, num_imagenes = "", 0

            resultado.paginas.append(PaginaPDF(numero, texto, num_imagenes))
    finally:
        doc.close()

    return resultado


def obtener_lineas(resultado: ResultadoPDF) -> list[tuple[int, int, str]]:
    """
    Convierte el texto de todas las páginas en una lista de líneas.
    Cada elemento: (número de página, número de línea en esa página, texto).
    Así, cada dato futuro podrá rastrearse hasta su posición en el PDF.
    """
    lineas = []
    for pagina in resultado.paginas:
        for n, linea in enumerate(pagina.texto.splitlines(), start=1):
            linea = linea.strip()
            if linea:
                lineas.append((pagina.numero, n, linea))
    return lineas