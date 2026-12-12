"""
Gráficos del Dashboard.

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


# Un color por trabajador cuando se grafican varios. Se repiten si hay más de 10.
COLORES_TRABAJADOR = ["#65458A", "#3F9A55", "#B8860B", "#2E86AB", "#C94C4C",
                      "#8A8A96", "#9673BD", "#5C8D2E", "#D17A22", "#1F5F7A"]


def grafico_tiempo_posterior(dias: pd.DataFrame) -> go.Figure | None:
    """
    Minutos posteriores a las 16:30 por jornada. `dias` es ResultadoHoras.dias.
    Un trabajador: dos series sobre el MISMO eje, definitivos (se suman) y referenciales (no se suman).
    Varios trabajadores: una serie de definitivos por persona, para no mezclar sus barras.
    """
    codigos = dias["codigo_empleado"].unique() if "codigo_empleado" in dias else []
    if len(codigos) > 1:
        return _tiempo_posterior_por_trabajador(dias)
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

def _diseno_barras(fig: go.Figure, titulo_y: str) -> go.Figure:
    fig.update_layout(
        height=320, margin=dict(l=0, r=8, t=8, b=8),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=COLOR_TEXTO, size=13),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    fig.update_yaxes(title_text=titulo_y, gridcolor=COLOR_REJILLA, zeroline=False)
    fig.update_xaxes(showgrid=False)
    return fig


def _tiempo_posterior_por_trabajador(dias: pd.DataFrame) -> go.Figure | None:
    sub = dias[dias["minutos_definitivos"].notna()]
    if sub.empty:
        return None
    fig = go.Figure()
    for i, ((codigo, nombre), g) in enumerate(sub.groupby(["codigo_empleado", "nombre_empleado"])):
        fig.add_trace(go.Bar(
            x=pd.to_datetime(g["fecha"]), y=g["minutos_definitivos"].astype(int), name=nombre.title(),
            marker=dict(color=COLORES_TRABAJADOR[i % len(COLORES_TRABAJADOR)]),
            customdata=[formatear_minutos(m) for m in g["minutos_definitivos"]],
            hovertemplate="%{x|%d/%m/%Y}<br>Tiempo posterior: %{customdata}<extra>" + nombre.title() + "</extra>",
        ))
    fig = _diseno_barras(fig, "Minutos después de las 16:30 (definitivos)")
    fig.update_layout(barmode="group")
    fig.update_xaxes(tickformat="%d/%m/%Y")
    return fig


def grafico_horas_extra_mensual(liquidacion: pd.DataFrame) -> go.Figure | None:
    """
    Horas suplementarias y extraordinarias por mes (suma de los trabajadores mostrados), apiladas.
    `liquidacion` es liquidacion.liquidar(...): una fila por trabajador y mes.
    """
    if liquidacion.empty:
        return None
    por_mes = liquidacion.groupby(["anio", "mes"])[["min_supl_50", "min_supl_100", "min_extra_100"]].sum()
    if int(por_mes.to_numpy().sum()) == 0:
        return None
    etiquetas = [f"{m:02d}/{a}" for a, m in por_mes.index]
    fig = go.Figure()
    for columna, nombre, color in [
        ("min_supl_50", "Suplementarias 50 %", MORADO),
        ("min_supl_100", "Suplementarias 100 %", "#2E86AB"),
        ("min_extra_100", "Extraordinarias 100 %", "#B8860B"),
    ]:
        horas = (por_mes[columna] / 60).round(2)
        if horas.sum() == 0:
            continue
        fig.add_trace(go.Bar(x=etiquetas, y=horas, name=nombre, marker=dict(color=color),
                             hovertemplate="%{x}<br>" + nombre + ": %{y:.2f} h<extra></extra>"))
    fig = _diseno_barras(fig, "Horas")
    fig.update_layout(barmode="stack")
    fig.update_xaxes(type="category")
    return fig
