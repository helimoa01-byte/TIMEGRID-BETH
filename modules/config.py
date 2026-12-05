"""
Configuración central de TIMEGRID_BETH
Todo valor que pueda cambiar (horarios, reglas, colores) vive aquí,
para no repetirlo ni olvidarlo en otros módulos.
"""

from datetime import time
from pathlib import Path

# --- Identidad ---
NOMBRE_APP = "TIMEGRID_BETH"
SUBTITULO = "Sistema inteligente de extracción y análisis de marcaciones laborales"

# --- Logotipo (carpeta assets/ en la raíz del proyecto) ---
# RAIZ_PROYECTO = carpeta que contiene app.py; se calcula sola, así funciona en cualquier equipo.
RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
LOGO_WEB = RAIZ_PROYECTO / "assets" / "logo_timegrid.png"        # 480 px de ancho: banner y barra lateral
LOGO_EXCEL = RAIZ_PROYECTO / "assets" / "logo_excel.png"         # 300 px, liviano: se repite en las 6 hojas
ICONO_PESTANA = RAIZ_PROYECTO / "assets" / "icono_timegrid.png"  # cuadrado de 256 px: pestaña del navegador

# --- Horario establecido ---
HORA_ENTRADA = time(8, 0)
HORA_SALIDA = time(16, 30)

# --- Regla para elegir entre varias marcaciones válidas del mismo evento ---
# Valores posibles: "primera" o "ultima".
# Se configura por evento, de forma independiente, como pediste.
REGLA_POR_EVENTO = {
    "INGRESO": "primera",
    "BREAK-OUT": "primera",
    "BREAK-IN": "ultima",
    "SALIDA": "ultima",
}

# --- Tipos de registro: nombre original -> columna del Grid ---
TIPOS_REGISTRO = {
    "INGRESO": "Ingreso",
    "BREAK-OUT": "Salida almuerzo",
    "BREAK-IN": "Entrada almuerzo",
    "SALIDA": "Salida jornada",
}

# --- Colores Lavender ---
COLORES = {
    "lavanda_claro": "#EDE4F7",
    "morado": "#9673BD",
    "morado_oscuro": "#65458A",
    "blanco": "#FFFFFF",
    "gris_suave": "#F5F5F7",
    "verde_suave": "#DFF2E1",
    "rojo_suave": "#F9D9D9",
    "amarillo_suave": "#FFF3CD",
}

# --- Color de fondo de cada fila según su severidad ---
COLOR_SEVERIDAD = {
    "rojo": COLORES["rojo_suave"],
    "amarillo": COLORES["amarillo_suave"],
    "gris": "#E6E6EA",
    "verde": COLORES["verde_suave"],
}

# --- Cálculo del tiempo posterior a las 16:30 ---
# ¿Qué marcaciones "ambiguas" impiden un cálculo DEFINITIVO?
#   "cualquiera": si CUALQUIER evento del día tiene más de una marcación válida (criterio estricto).
#   "salida":     solo si es la SALIDA la que tiene más de una (es la que usa el cálculo).
# En ambos casos, un día sin sus 4 marcaciones nunca es definitivo.
AMBIGUEDAD_BLOQUEA = "cualquiera"