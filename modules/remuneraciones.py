"""
Registro de remuneraciones, con almacenamiento persistente en SQLite.

Responsabilidad: guardar la remuneración mensual de cada trabajador y responder
"¿cuánto ganaba esta persona en esta fecha?". No calcula horas ni recargos.

Por qué SQLite:
    Es una base de datos completa guardada en UN archivo (datos/timegrid.db). Viene incluida
    en Python (módulo `sqlite3`), no necesita instalar un servidor y los datos no se pierden
    al cerrar Streamlit.

Cómo se guarda (dos tablas):

    trabajadores                         remuneraciones
    ┌────────┬──────────────┐            ┌────┬────────┬────────────────┬───────────────┬──────┐
    │ codigo │ nombre       │◄───────────│ id │ codigo │ monto_centavos │ vigente_desde │ nota │
    └────────┴──────────────┘            └────┴────────┴────────────────┴───────────────┴──────┘

    - La remuneración es FIJA mientras no se actualice: para conocer el sueldo de una fecha se
      busca el registro con la "vigente_desde" más reciente que no sea posterior a esa fecha.
      Así, si en marzo de 2025 sube el sueldo, enero y febrero conservan el valor anterior.
    - El dinero se guarda en CENTAVOS (número entero): 1250.75 dólares -> 125075 centavos.
      Los números decimales de la computadora (float) no representan exacto 0.1, 0.2...;
      los enteros sí. Para devolver el valor se usa Decimal, que tampoco pierde precisión.
"""

import sqlite3
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd

from modules.config import COL_CODIGO, COL_NOMBRE

RUTA_BD = Path(__file__).resolve().parent.parent / "datos" / "timegrid.db"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS trabajadores (
    codigo          TEXT PRIMARY KEY,
    nombre          TEXT NOT NULL,
    actualizado_en  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS remuneraciones (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo          TEXT    NOT NULL REFERENCES trabajadores(codigo),
    monto_centavos  INTEGER NOT NULL CHECK (monto_centavos > 0),
    vigente_desde   TEXT    NOT NULL,                 -- AAAA-MM-DD
    registrado_en   TEXT    NOT NULL,
    nota            TEXT    NOT NULL DEFAULT '',
    UNIQUE (codigo, vigente_desde)                    -- un solo valor por persona y fecha de inicio
);
"""


class ErrorRemuneracion(ValueError):
    """Dato inválido (monto, fecha o trabajador). El mensaje se puede mostrar al usuario."""


def conectar(ruta: Path = RUTA_BD) -> sqlite3.Connection:
    """Abre la base (la crea si no existe) y se asegura de que las tablas existan."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta)
    con.execute("PRAGMA foreign_keys = ON")       # SQLite no revisa las relaciones si no se pide
    con.executescript(ESQUEMA)
    return con


def a_centavos(monto) -> int:
    """'1250.75', 1250.75 o Decimal('1250.75') -> 125075. Rechaza negativos, cero y más de 2 decimales."""
    try:
        valor = Decimal(str(monto).strip().replace(",", "."))
    except (InvalidOperation, AttributeError):
        raise ErrorRemuneracion(f"«{monto}» no es un monto válido.") from None
    if valor <= 0:
        raise ErrorRemuneracion("La remuneración debe ser mayor que cero.")
    if valor != valor.quantize(Decimal("0.01")):
        raise ErrorRemuneracion("La remuneración admite como máximo 2 decimales (centavos).")
    return int(valor * 100)


def a_dolares(centavos: int) -> Decimal:
    """125075 -> Decimal('1250.75')"""
    return (Decimal(centavos) / 100).quantize(Decimal("0.01"))


def registrar_trabajador(codigo: str, nombre: str, ruta: Path = RUTA_BD) -> None:
    """Crea o actualiza el nombre de un trabajador (el código es su identificación)."""
    codigo, nombre = str(codigo).strip(), " ".join(str(nombre).split())
    if not codigo or not nombre:
        raise ErrorRemuneracion("El trabajador necesita identificación y nombre.")
    with closing(conectar(ruta)) as con, con:
        con.execute(
            "INSERT INTO trabajadores (codigo, nombre, actualizado_en) VALUES (?, ?, ?) "
            "ON CONFLICT(codigo) DO UPDATE SET nombre = excluded.nombre, actualizado_en = excluded.actualizado_en",
            (codigo, nombre, datetime.now().isoformat(timespec="seconds")),
        )


def registrar_remuneracion(codigo: str, nombre: str, monto, vigente_desde: date, nota: str = "",
                           ruta: Path = RUTA_BD) -> None:
    """
    Guarda la remuneración mensual de un trabajador desde una fecha.
    Si ya había un valor con la MISMA fecha de inicio, se corrige (no se duplica).
    Los "?" son parámetros: sqlite3 escapa los valores, así un texto nunca se ejecuta como SQL.
    """
    if not isinstance(vigente_desde, date):
        raise ErrorRemuneracion("Indica desde qué fecha rige la remuneración.")
    centavos = a_centavos(monto)
    registrar_trabajador(codigo, nombre, ruta)
    with closing(conectar(ruta)) as con, con:            # `with con`: confirma (commit) o deshace todo junto
        con.execute(
            "INSERT INTO remuneraciones (codigo, monto_centavos, vigente_desde, registrado_en, nota) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(codigo, vigente_desde) DO UPDATE SET monto_centavos = excluded.monto_centavos, "
            "registrado_en = excluded.registrado_en, nota = excluded.nota",
            (str(codigo).strip(), centavos, vigente_desde.isoformat(),
             datetime.now().isoformat(timespec="seconds"), str(nota or "").strip()),
        )


def eliminar_remuneracion(id_registro: int, ruta: Path = RUTA_BD) -> None:
    with closing(conectar(ruta)) as con, con:
        con.execute("DELETE FROM remuneraciones WHERE id = ?", (int(id_registro),))


def historial(codigo: str | None = None, ruta: Path = RUTA_BD) -> pd.DataFrame:
    """Todos los registros (o los de un trabajador), del más reciente al más antiguo."""
    sql = ("SELECT r.id, r.codigo, t.nombre, r.monto_centavos, r.vigente_desde, r.registrado_en, r.nota "
           "FROM remuneraciones r JOIN trabajadores t ON t.codigo = r.codigo")
    params: tuple = ()
    if codigo is not None:
        sql += " WHERE r.codigo = ?"
        params = (str(codigo),)
    sql += " ORDER BY r.codigo, r.vigente_desde DESC"
    with closing(conectar(ruta)) as con:
        h = pd.read_sql_query(sql, con, params=params)
    h["monto"] = h["monto_centavos"].map(a_dolares)
    h["vigente_desde"] = pd.to_datetime(h["vigente_desde"]).dt.date
    return h.rename(columns={"codigo": COL_CODIGO, "nombre": COL_NOMBRE})


def tabla_vigencias(ruta: Path = RUTA_BD) -> dict[str, list[tuple[date, Decimal]]]:
    """{código: [(vigente_desde, monto), ...] ordenado por fecha}. Se lee UNA vez para muchas consultas."""
    h = historial(ruta=ruta).sort_values([COL_CODIGO, "vigente_desde"])
    tabla: dict[str, list] = {}
    for c, f, m in zip(h[COL_CODIGO], h["vigente_desde"], h["monto"]):
        tabla.setdefault(c, []).append((f, m))
    return tabla


def remuneracion_en(codigo: str, fecha: date, vigencias: dict) -> Decimal | None:
    """
    Remuneración mensual vigente en `fecha` (None si no hay ningún registro que la cubra).
    Recorre las vigencias de la más antigua a la más reciente y se queda con la última que ya regía.
    """
    vigente = None
    for desde, monto in vigencias.get(str(codigo), []):
        if desde <= fecha:
            vigente = monto
        else:
            break
    return vigente


def resumen_actual(trabajadores: dict, ruta: Path = RUTA_BD, al: date | None = None) -> pd.DataFrame:
    """
    Una fila por trabajador (los del lote + los que ya están en la base), con su remuneración vigente
    a la fecha `al` (hoy, si se omite) y desde cuándo rige.
    `trabajadores`: {código: nombre} de los PDF cargados.
    """
    al = al or date.today()
    vig = tabla_vigencias(ruta)
    with closing(conectar(ruta)) as con:
        en_bd = dict(con.execute("SELECT codigo, nombre FROM trabajadores").fetchall())
    todos = {**en_bd, **trabajadores}                      # el nombre del PDF tiene prioridad
    filas = []
    for codigo in sorted(todos, key=lambda c: todos[c]):
        lista = [(d, m) for d, m in vig.get(codigo, []) if d <= al]
        filas.append({
            COL_CODIGO: codigo,
            COL_NOMBRE: todos[codigo],
            "remuneracion": lista[-1][1] if lista else None,
            "vigente_desde": lista[-1][0] if lista else None,
            "registros": len(vig.get(codigo, [])),
            "en_lote": codigo in trabajadores,
        })
    return pd.DataFrame(filas, columns=[COL_CODIGO, COL_NOMBRE, "remuneracion", "vigente_desde",
                                        "registros", "en_lote"])
