"""
Avisos de despliegue (publicación en internet).

En tu computadora, TIMEGRID BETH guarda las remuneraciones y los ajustes en archivos locales
(datos/timegrid.db, datos/ajustes_calculo.csv) que se conservan entre sesiones.

En un servicio como Streamlit Community Cloud, el disco del servidor es TEMPORAL: al reiniciar
o volver a desplegar la app, esos archivos se borran sin posibilidad de recuperarlos. Este módulo
permite que la app lo sepa y lo AVISE, para que nadie confíe en un dato que va a desaparecer.

Cómo se activa (solo en el servidor; en tu computadora no hace falta nada):
    En Streamlit Community Cloud → la app → Settings → Secrets, escribir:
        TIMEGRID_ALMACENAMIENTO = "temporal"
    (También sirve una variable de entorno con ese nombre, para otros servicios.)

No cambia ningún cálculo ni quita funciones: solo muestra avisos.
"""

import os

import streamlit as st

CLAVE = "TIMEGRID_ALMACENAMIENTO"


def almacenamiento_temporal() -> bool:
    """True si la app corre en un servidor cuyo disco se borra al reiniciar."""
    valor = os.environ.get(CLAVE)
    if valor is None:
        try:
            # st.secrets lee .streamlit/secrets.toml (o los "Secrets" del servicio de alojamiento).
            # Si no existe ningún archivo de secretos, Streamlit lanza un error: se trata como "no".
            valor = st.secrets.get(CLAVE)
        except Exception:
            valor = None
    return str(valor or "").strip().lower() == "temporal"


def aviso_datos_temporales(que: str) -> None:
    """Muestra el aviso en la página que guarda datos (`que`: 'remuneraciones', 'ajustes'...)."""
    if almacenamiento_temporal():
        st.warning(
            f"**Modo en línea: las {que} se guardan de forma TEMPORAL.** El servidor borra sus archivos al "
            "reiniciarse o actualizarse, y los datos no se pueden recuperar. No registres aquí información "
            "real que necesites conservar; para uso real, ejecuta TIMEGRID BETH en tu computadora "
            "(ver README) o conecta una base de datos externa."
        )


def aviso_privacidad_carga() -> None:
    """En línea, recuerda que los PDF se procesan en el servidor (en memoria; no se guardan en disco)."""
    if almacenamiento_temporal():
        st.info(
            "**Modo en línea.** Los PDF se procesan en la memoria del servidor de alojamiento y no se guardan "
            "en disco, pero sí viajan a ese servidor. Usa solo documentos que estés autorizado a procesar fuera "
            "de tu institución."
        )
