"""
Limpieza de marcaciones y detección de duplicados.

Responsabilidad: tomar los registros extraídos y AÑADIRLES información, sin borrar ninguno:
    - estado:        ¿es una marcación válida, fallida, sin dedo, no clasificable...?
    - duplicado:     ¿es una copia exacta de otra marcación?
    - seleccionada:  ¿es la marcación que irá al Grid, según la regla primera/última?
    - situacion:     destino final de cada registro (resumen de lo anterior)

Regla de oro: el DataFrame que sale tiene EXACTAMENTE las mismas filas que el que entró.
"""

import numpy as np
import pandas as pd

from modules.config import CLAVE_JORNADA, COL_CODIGO, REGLA_POR_EVENTO
from modules.data_extractor import EVENTO_OTRO

# --- Estado de cada registro (según su resultado y su tipo) ---
ESTADO_VALIDO = "Válido"
ESTADO_FALLIDO = "Fallido"
ESTADO_SIN_DEDO = "No puso Ded"
ESTADO_DESCONOCIDO = "Resultado desconocido"
ESTADO_NO_CLASIFICABLE = "No clasificable"

# --- Situación final de cada registro ---
SIT_GRID = "En el Grid"
SIT_NO_ELEGIDA = "Válida no elegida"
SIT_DUPLICADO = "Duplicado"
SIT_NO_VALIDA = "No válida"
SIT_NO_CLASIFICABLE = "No clasificable"

REGLAS_PERMITIDAS = ("primera", "ultima")

# Dos registros son "copia exacta" si coinciden en estas columnas.
# Se ignora el equipo: si dos lectores registran lo mismo en el mismo minuto, es el mismo evento.
# El código del trabajador va primero: la misma hora de DOS personas nunca es un duplicado.
CLAVE_DUPLICADO = [COL_CODIGO, "fecha", "tipo_original", "hora", "resultado_cat"]

# Grupo dentro del cual se elige UNA marcación: (trabajador, fecha, evento)
CLAVE_EVENTO = CLAVE_JORNADA + ["evento"]


def combinar_reglas(reglas: dict | None = None) -> dict:
    """Mezcla las reglas del usuario con las de config.py y valida que sean correctas."""
    combinadas = {**REGLA_POR_EVENTO, **(reglas or {})}
    for tipo, regla in combinadas.items():
        if regla not in REGLAS_PERMITIDAS:
            raise ValueError(f"Regla inválida para {tipo}: '{regla}'. Use 'primera' o 'ultima'.")
    return combinadas


def limpiar(registros: pd.DataFrame, reglas: dict | None = None) -> pd.DataFrame:
    """
    Devuelve una copia de `registros` con las columnas nuevas:
    estado, duplicado, id_original, es_candidato, n_validas_evento, seleccionada, situacion.
    """
    reglas = combinar_reglas(reglas)
    df = registros.copy()

    # 1) Estado: ¿sirve este registro para el Grid?
    df["estado"] = np.select(
        [
            df["evento"] == EVENTO_OTRO,
            df["resultado_cat"] == "OK",
            df["resultado_cat"] == "Fallido",
            df["resultado_cat"] == "No puso Ded",
        ],
        [ESTADO_NO_CLASIFICABLE, ESTADO_VALIDO, ESTADO_FALLIDO, ESTADO_SIN_DEDO],
        default=ESTADO_DESCONOCIDO,
    )

    # 2) Duplicados: la primera aparición NO es duplicado; las copias sí.
    df["duplicado"] = df.duplicated(subset=CLAVE_DUPLICADO, keep="first")
    primero = df.groupby(CLAVE_DUPLICADO)["id_registro"].transform("min")
    df["id_original"] = primero.where(df["duplicado"]).astype("Int64")

    # 3) Candidatas al Grid: válidas y que no sean copias
    df["es_candidato"] = (df["estado"] == ESTADO_VALIDO) & ~df["duplicado"]
    cand = df[df["es_candidato"]]
    conteo = cand.groupby(CLAVE_EVENTO)["id_registro"].transform("count")
    df["n_validas_evento"] = conteo.reindex(df.index).fillna(0).astype(int)

    # 4) Elegir UNA candidata por (trabajador, fecha, evento) según la regla del evento
    cand = cand.sort_values(["fecha_hora", "id_registro"])        # orden cronológico
    posicion = cand.groupby(CLAVE_EVENTO).cumcount()               # 0 = la más temprana
    total = df.loc[cand.index, "n_validas_evento"]
    regla = cand["tipo_original"].map(reglas)
    elegida = ((regla == "primera") & (posicion == 0)) | ((regla == "ultima") & (posicion == total - 1))
    df["seleccionada"] = False
    df.loc[cand.index[elegida.to_numpy()], "seleccionada"] = True

    # 5) Situación final (el primer criterio que se cumple gana)
    df["situacion"] = np.select(
        [
            df["estado"] == ESTADO_NO_CLASIFICABLE,
            df["duplicado"],
            df["estado"] != ESTADO_VALIDO,
            df["seleccionada"],
        ],
        [SIT_NO_CLASIFICABLE, SIT_DUPLICADO, SIT_NO_VALIDA, SIT_GRID],
        default=SIT_NO_ELEGIDA,
    )

    if len(df) != len(registros):  # protección: jamás debe perderse una fila
        raise RuntimeError("La limpieza cambió el número de registros. Esto no debería ocurrir.")
    return df