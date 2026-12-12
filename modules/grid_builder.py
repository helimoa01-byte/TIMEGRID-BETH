"""
Construcción del Grid.

Responsabilidad: convertir los registros ya limpiados y validados en UNA fila por fecha,
con las cuatro marcaciones en sus columnas. No decide qué marcación se conserva (eso ya lo
hizo data_cleaner con la columna `seleccionada`) y no valida nada (eso lo hizo validation):
solo ACOMODA lo que ya está decidido.

Principios:
    - Una jornada (trabajador, fecha) = una fila. Si dos trabajadores marcaron el mismo día,
      son DOS filas distintas. Las fechas sin registros también aparecen, marcadas.
    - Una celda vacía significa "no hay marcación válida": jamás se inventa una hora.
    - Cada celda guarda el id del registro del que viene (trazabilidad con el PDF).
"""

import pandas as pd

from modules.config import CLAVE_JORNADA, COL_CODIGO, COL_NOMBRE, TIPOS_REGISTRO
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
    [COL_CODIGO, COL_NOMBRE, "fecha", "dia"] + EVENTOS
    + ["estado_dia", "n_registros", "observaciones", "semaforo"]
    + list(COLUMNA_ID.values())
)


def construir_grid(registros: pd.DataFrame, validacion: ResultadoValidacion,
                   anotar=None) -> pd.DataFrame:
    """
    `registros`: salida de data_cleaner.limpiar().
    `validacion`: salida de validation.validar() calculada con ESOS mismos registros.
    Devuelve un DataFrame con una fila por jornada (código del trabajador, fecha). Las horas son objetos `datetime.time`
    (o vacías); el formato de texto se aplica después, solo para mostrar.
    """
    # 1) Solo las marcaciones elegidas para el Grid (a lo sumo una por trabajador, fecha y evento)
    elegidas = registros[registros["seleccionada"]]

    # 2) pivot: pasa de "una fila por marcación" a "una fila por jornada, una columna por evento".
    #    El índice es DOBLE (código, fecha): así las 07:51 de un trabajador nunca caen en la
    #    fila de otro que marcó el mismo día.
    #    Si hubiera DOS elegidas para el mismo (código, fecha, evento), pivot lanza ValueError:
    #    es una red de seguridad contra un error de lógica en la limpieza.
    horas = elegidas.pivot(index=CLAVE_JORNADA, columns="evento", values="hora").reindex(columns=EVENTOS)
    ids = elegidas.pivot(index=CLAVE_JORNADA, columns="evento", values="id_registro").reindex(columns=EVENTOS)
    ids.columns = [COLUMNA_ID[e] for e in ids.columns]

    # 3) La lista de jornadas sale de validación.dias: incluye los días con registros
    #    y los días laborables sin registros de cada trabajador. Así ninguna fecha "desaparece".
    base = validacion.dias[CLAVE_JORNADA + [COL_NOMBRE, "dia", "estado_dia", "n_registros",
                                            "observaciones", "semaforo"]]
    grid = (
        base.merge(horas, left_on=CLAVE_JORNADA, right_index=True, how="left")
            .merge(ids, left_on=CLAVE_JORNADA, right_index=True, how="left")
    )
    for col in COLUMNA_ID.values():
        grid[col] = grid[col].astype("Int64")

    grid = grid[COLUMNAS_GRID].sort_values(CLAVE_JORNADA).reset_index(drop=True)

    # 4) Comprobaciones: el Grid debe reflejar exactamente lo decidido antes
    if grid.duplicated(CLAVE_JORNADA).any():
        raise RuntimeError("El Grid tiene una jornada (trabajador, fecha) repetida.")
    if len(grid) != len(validacion.dias):
        raise RuntimeError("El Grid no tiene el mismo número de jornadas que la validación.")

    # 5) Calendario: `anotar` es una función que añade tipo de día e inclusión en el
    #    cálculo (calendario.anotar_jornadas con sus parámetros ya fijados). Es opcional, así el
    #    Grid se puede seguir construyendo sin calendario.
    if anotar is not None:
        grid = anotar(grid)
    if int(grid[EVENTOS].notna().sum().sum()) != len(elegidas):
        raise RuntimeError("Alguna marcación elegida no llegó al Grid (o llegó de más).")
    return grid


def _texto_hora(h) -> str | None:
    """07:59 con cero inicial, para que el texto ordene bien. Vacío si no hay marcación."""
    return None if pd.isna(h) else f"{h.hour:02d}:{h.minute:02d}"


def _texto_horas(minutos) -> str:
    """Minutos -> horas con 2 decimales para MOSTRAR (135 -> '2.25'). Vacío si no hay cálculo."""
    return "" if minutos is None or pd.isna(minutos) else f"{int(minutos) / 60:.2f}"


def vista_grid(grid: pd.DataFrame) -> pd.DataFrame:
    """
    Prepara el Grid para mostrarlo en la tabla interactiva (con el orden de columnas definido).
    - Fecha como texto ISO (2024-01-19): ordena cronológicamente; se muestra como 19/01/2024.
    - Horas como texto HH:MM: en blanco si falta la marcación.
    - Si el Grid trae el calendario o el cálculo legal (horas_extra.anexar_a_grid),
      se agregan sus columnas; si no, la vista funciona igual que antes.
    """
    v = pd.DataFrame({
        "Trabajador": grid[COL_NOMBRE],
        "Identificación": grid[COL_CODIGO],
        "Fecha": grid["fecha"].map(lambda f: f.isoformat()),
        "Día": grid["dia"].str.capitalize(),
    })
    if "tipo_dia" in grid:
        v["Tipo de día"] = grid["tipo_dia"]
    for evento in EVENTOS:
        v[evento] = grid[evento].map(_texto_hora)
    if "minutos_trabajados" in grid:
        v["Horas trabajadas"] = grid["minutos_trabajados"].map(_texto_horas)
        v["Horas extra (legal)"] = grid["minutos_extra"].map(_texto_horas)
    v["Estado"] = grid["estado_dia"]
    v["Observaciones"] = grid["observaciones"]
    if "minutos_trabajados" in grid:
        v["Remuneración"] = grid["remuneracion"].map(lambda m: "" if m is None or pd.isna(m) else f"{m:,.2f}")
        # Importe del día: suma de los importes de cada concepto, ya redondeados a 2 decimales
        v["Valor del día (USD)"] = grid["valor_dia"].map(
            lambda m: "" if m is None or pd.isna(m) else f"{m:,.2f}")
        v["Cálculo legal"] = grid["estado_legal"].fillna("")
    if "tipo_dia" in grid:
        v["Día especial"] = grid["dia_especial"]
        v["Cuenta para extras"] = grid["incluir_calculo"].map({True: "Sí", False: "No"})
    v["Marcaciones en el PDF"] = grid["n_registros"]
    v["semaforo"] = grid["semaforo"]
    return v


def detalle_jornada(registros: pd.DataFrame, fecha, codigo: str | None = None) -> pd.DataFrame:
    """
    Todos los registros originales de una jornada (también los descartados), en orden de hora.
    `codigo`: trabajador. Si se omite, se usan todos los trabajadores de esa fecha (útil solo
    cuando hay un único trabajador cargado; se conserva así para no romper llamadas anteriores).
    """
    mascara = registros["fecha"] == fecha
    if codigo is not None:
        mascara &= registros[COL_CODIGO] == codigo
    d = registros[mascara].sort_values(["hora", "id_registro"])
    return d.reset_index(drop=True)