"""
Gráficos del Dashboard (Etapa 9).

Responsabilidad: construir las figuras de Plotly a partir de los resultados ya calculados.
No usa Streamlit: cada función recibe datos y devuelve una figura (o None si no hay nada
que graficar). Así se pueden probar sin abrir la aplicación.

Criterios de diseño: un solo eje, barras delgadas, etiquetas directas con el valor,
cuadrícula discreta y colores fijos por categoría (el mismo color siempre significa lo mismo).
"""

import pandas as pd
import plotly.graph_objects as go

from modules.overtime import formatear_minutos

COLOR_TEXTO = "#3C3C43"
COLOR_REJILLA = "#ECECF0"
MORADO = "#65458A"
MORADO_CLARO = "#B7A4D1"

# Un color fijo por situación. Son versiones más fuertes que los fondos suaves de las tablas,
# porque una barra fina sobre fondo blanco necesita más contraste.
COLORES_SITUACION = {
    "En el Grid": "#3F9A55",          # verde: va al Grid
    "Válida no elegida": "#9673BD",   # morado: válida, pero la regla eligió otra
    "Duplicado": "#B8860B",           # ámbar: copia exacta
    "No válida": "#C94C4C",           # rojo: fallida o sin dedo
    "No clasificable": "#8A8A96",     # gris: fuera de las 4 marcaciones
}


def _porcentaje(n: int, total: int) -> str:
    return f"{n / total * 100:.1f}".replace(".", ",") + " %"


def _barras_horizontales(etiquetas: list, valores: list, colores: list) -> go.Figure:
    total = sum(valores)
    textos = [f"{v}  ·  {_porcentaje(v, total)}" for v in valores]
    fig = go.Figure(go.Bar(
        x=valores, y=etiquetas, orientation="h",
        marker=dict(color=colores), text=textos, textposition="outside", cliponaxis=False,
        hovertemplate="%{y}: %{x}<extra></extra>",
    ))
    fig.update_layout(
        height=46 * len(etiquetas) + 30, margin=dict(l=0, r=8, t=8, b=8),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=COLOR_TEXTO, size=13), showlegend=False, bargap=0.5,
    )
    fig.update_yaxes(autorange="reversed", showgrid=False, linecolor=COLOR_REJILLA)   # primera categoría arriba
    fig.update_xaxes(visible=False, range=[0, max(valores) * 1.45])                  # espacio para la etiqueta
    return fig


def grafico_distribucion(situaciones: dict) -> go.Figure | None:
    """Destino de cada marcación extraída. Las barras suman el total de marcaciones."""
    etiquetas = list(COLORES_SITUACION)
    valores = [int(situaciones.get(e, 0)) for e in etiquetas]
    if sum(valores) == 0:
        return None
    return _barras_horizontales(etiquetas, valores, list(COLORES_SITUACION.values()))


def grafico_novedades(novedades_por_tipo: dict) -> go.Figure | None:
    """Cantidad de novedades por tipo, de mayor a menor. Solo los tipos que ocurrieron."""
    items = sorted(((t, n) for t, n in novedades_por_tipo.items() if n > 0), key=lambda x: -x[1])
    if not items:
        return None
    etiquetas, valores = zip(*items)
    return _barras_horizontales(list(etiquetas), list(valores), [MORADO] * len(valores))


def grafico_tiempo_posterior(dias: pd.DataFrame) -> go.Figure | None:
    """
    Minutos posteriores a las 16:30 por jornada. `dias` es ResultadoHoras.dias.
    Dos series sobre el MISMO eje: definitivos (los que se suman) y referenciales (no se suman).
    """
    fig = go.Figure()
    hay_datos = False
    for columna, nombre, color in [
        ("minutos_definitivos", "Definitivo (se suma)", MORADO),
        ("minutos_referenciales", "Referencial (no se suma)", MORADO_CLARO),
    ]:
        sub = dias[dias[columna].notna()]
        if sub.empty:
            continue
        hay_datos = True
        fig.add_trace(go.Bar(
            x=pd.to_datetime(sub["fecha"]), y=sub[columna].astype(int), name=nombre,
            marker=dict(color=color), width=0.8 * 86_400_000,       # 0,8 días de ancho, en milisegundos
            customdata=[formatear_minutos(m) for m in sub[columna]],
            hovertemplate="%{x|%d/%m/%Y}<br>Tiempo posterior: %{customdata}<extra>" + nombre + "</extra>",
        ))
    if not hay_datos:
        return None
    fig.update_layout(
        height=320, margin=dict(l=0, r=8, t=8, b=8), barmode="overlay",
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=COLOR_TEXTO, size=13),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    fig.update_yaxes(title_text="Minutos después de las 16:30", gridcolor=COLOR_REJILLA, zeroline=False)
    fig.update_xaxes(showgrid=False, tickformat="%d/%m/%Y")
    return fig