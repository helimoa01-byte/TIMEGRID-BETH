"""
Construcción del Grid (Etapa 7).

Responsabilidad: convertir los registros ya limpiados y validados en UNA fila por fecha,
con las cuatro marcaciones en sus columnas. No decide qué marcación se conserva (eso ya lo
hizo data_cleaner con la columna `seleccionada`) y no valida nada (eso lo hizo validation):
solo ACOMODA lo que ya está decidido.

Principios:
    - Una fecha = una fila (las fechas sin registros también aparecen, marcadas).
    - Una celda vacía significa "no hay marcación válida": jamás se inventa una hora.
    - Cada celda guarda el id del registro del que viene (trazabilidad con el PDF).
"""

import pandas as pd

from modules.config import TIPOS_REGISTRO
from modules.validation import ResultadoValidacion

# Nombres de las 4 columnas de marcación, en el orden de la jornada:
# Ingreso, Salida almuerzo, Entrada almuerzo, Salida jornada
EVENTOS = list(TIPOS_REGISTRO.values())

# Columna donde se guarda el id del registro de origen de cada marcación
COLUMNA_ID = {
    "Ingreso": "id_ingreso",
    "Salida almuerzo": "id_salida_almuerzo",
    "Entrada almuerzo": "id_entrada_almuerzo",
    "Salida jornada": "id_salida_jornada",
}

COLUMNAS_GRID = (
    ["fecha", "dia"] + EVENTOS
    + ["estado_dia", "n_registros", "observaciones", "semaforo"]
    + list(COLUMNA_ID.values())
)


def construir_grid(registros: pd.DataFrame, validacion: ResultadoValidacion) -> pd.DataFrame:
    """
    `registros`: salida de data_cleaner.limpiar().
    `validacion`: salida de validation.validar() calculada con ESOS mismos registros.
    Devuelve un DataFrame con una fila por fecha. Las horas son objetos `datetime.time`
    (o vacías); el formato de texto se aplica después, solo para mostrar.
    """
    # 1) Solo las marcaciones elegidas para el Grid (a lo sumo una por fecha y evento)
    elegidas = registros[registros["seleccionada"]]

    # 2) pivot: pasa de "una fila por marcación" a "una fila por fecha, una columna por evento".
    #    Si hubiera DOS elegidas para el mismo (fecha, evento), pivot lanza ValueError:
    #    es una red de seguridad contra un error de lógica en la limpieza.
    horas = elegidas.pivot(index="fecha", columns="evento", values="hora").reindex(columns=EVENTOS)
    ids = elegidas.pivot(index="fecha", columns="evento", values="id_registro").reindex(columns=EVENTOS)
    ids.columns = [COLUMNA_ID[e] for e in ids.columns]

    # 3) La lista de fechas sale de validación.dias: incluye los días con registros
    #    y los días laborables sin registros. Así ninguna fecha "desaparece".
    base = validacion.dias[["fecha", "dia", "estado_dia", "n_registros", "observaciones", "semaforo"]]
    grid = (
        base.merge(horas, left_on="fecha", right_index=True, how="left")
            .merge(ids, left_on="fecha", right_index=True, how="left")
    )
    for col in COLUMNA_ID.values():
        grid[col] = grid[col].astype("Int64")

    grid = grid[COLUMNAS_GRID].sort_values("fecha").reset_index(drop=True)

    # 4) Comprobaciones: el Grid debe reflejar exactamente lo decidido antes
    if not grid["fecha"].is_unique:
        raise RuntimeError("El Grid tiene una fecha repetida.")
    if len(grid) != len(validacion.dias):
        raise RuntimeError("El Grid no tiene el mismo número de fechas que la validación.")
    if int(grid[EVENTOS].notna().sum().sum()) != len(elegidas):
        raise RuntimeError("Alguna marcación elegida no llegó al Grid (o llegó de más).")
    return grid


def _texto_hora(h) -> str | None:
    """07:59 con cero inicial, para que el texto ordene bien. Vacío si no hay marcación."""
    return None if pd.isna(h) else f"{h.hour:02d}:{h.minute:02d}"


def vista_grid(grid: pd.DataFrame) -> pd.DataFrame:
    """
    Prepara el Grid para mostrarlo en la tabla interactiva.
    - Fecha como texto ISO (2024-01-19): ordena cronológicamente; se muestra como 19/01/2024.
    - Horas como texto HH:MM: en blanco si falta la marcación.
    """
    v = pd.DataFrame({
        "Fecha": grid["fecha"].map(lambda f: f.isoformat()),
        "Día": grid["dia"].str.capitalize(),
    })
    for evento in EVENTOS:
        v[evento] = grid[evento].map(_texto_hora)
    v["Estado"] = grid["estado_dia"]
    v["Marcaciones en el PDF"] = grid["n_registros"]
    v["Observaciones"] = grid["observaciones"]
    v["semaforo"] = grid["semaforo"]
    return v


def detalle_jornada(registros: pd.DataFrame, fecha) -> pd.DataFrame:
    """Todos los registros originales de una fecha (también los descartados), en orden de hora."""
    d = registros[registros["fecha"] == fecha].sort_values(["hora", "id_registro"])
    return d.reset_index(drop=True)