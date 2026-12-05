"""
Verificación completa de TIMEGRID BETH con un PDF real (Etapa 11).

Cómo usarlo (desde la carpeta raíz del proyecto, con el entorno virtual activo):

    python verificar_pdf_real.py                     # usa el primer PDF de documentos/
    python verificar_pdf_real.py ruta/al/archivo.pdf

Recorre TODO el sistema (lectura, extracción, limpieza, validación, Grid, cálculo de tiempo
y Excel) y comprueba reglas de coherencia que deben cumplirse con cualquier PDF correcto:
nada se pierde, nada se inventa y cada cifra coincide con su origen.

Termina con código 0 si todo está correcto y con código 1 si alguna comprobación falla.
Es solo lectura: no modifica ningún archivo.
"""

import io
import itertools
import sys
import time
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from modules.config import REGLA_POR_EVENTO, TIPOS_REGISTRO
from modules.data_cleaner import ESTADO_FALLIDO, ESTADO_SIN_DEDO, limpiar
from modules.data_extractor import extraer_marcaciones
from modules.excel_export import FILA_ENCABEZADO, generar_excel, resumen_hojas
from modules.grid_builder import COLUMNA_ID, EVENTOS, construir_grid
from modules.overtime import (
    CALC_DEFINITIVO, CALC_SIN_SALIDA, calcular_horas, minutos_posteriores,
)
from modules.pdf_reader import leer_pdf
from modules.validation import validar

fallos: list[str] = []
avisos: list[str] = []


def titulo(texto: str) -> None:
    print(f"\n=== {texto} " + "=" * max(0, 70 - len(texto)))


def comprobar(nombre: str, condicion: bool, detalle: str = "") -> None:
    """Imprime ✔ o ✘. Una comprobación fallida se acumula y hace que el script termine con error."""
    marca = "✔" if condicion else "✘"
    print(f"  {marca} {nombre}" + (f"  [{detalle}]" if detalle else ""))
    if not condicion:
        fallos.append(nombre + (f" [{detalle}]" if detalle else ""))


def aviso(texto: str) -> None:
    print(f"  ! {texto}")
    avisos.append(texto)


def nulo(x) -> bool:
    return x is None or bool(pd.isna(x))


# ----------------------------------------------------------------------------
# 0. Archivo
# ----------------------------------------------------------------------------
if len(sys.argv) > 1:
    ruta = Path(sys.argv[1])
else:
    pdfs = sorted(Path("documentos").glob("*.pdf"))
    if not pdfs:
        raise SystemExit("No hay ningún PDF en documentos/ (o indica la ruta como argumento).")
    ruta = pdfs[0]
if not ruta.exists():
    raise SystemExit(f"No existe el archivo: {ruta}")

print(f"Archivo: {ruta.name}  ({ruta.stat().st_size / 1024:.1f} KB)")
t0 = time.perf_counter()

# ----------------------------------------------------------------------------
# 1. Lectura del PDF
# ----------------------------------------------------------------------------
titulo("1. Lectura del PDF")
pdf = leer_pdf(ruta.read_bytes())
comprobar("El PDF se pudo leer", pdf.exitoso, pdf.error or "")
if not pdf.exitoso:
    raise SystemExit("No se puede continuar sin leer el PDF.")
print(f"    páginas: {pdf.num_paginas} · con texto: {len(pdf.paginas_con_texto)} · "
      f"escaneadas: {len(pdf.paginas_ocr)} · en blanco: {len(pdf.paginas_vacias)}")
comprobar("Se leyeron todas las páginas con texto", len(pdf.paginas_con_texto) + len(pdf.paginas_vacias) == pdf.num_paginas)
comprobar("Ninguna página necesita OCR", not pdf.necesita_ocr, f"páginas {pdf.paginas_ocr}" if pdf.necesita_ocr else "")
comprobar("Ninguna página falló al leerse", not pdf.errores_pagina, "; ".join(pdf.errores_pagina))

# ----------------------------------------------------------------------------
# 2. Extracción
# ----------------------------------------------------------------------------
titulo("2. Extracción de marcaciones")
ext = extraer_marcaciones(pdf)
n = ext.num_registros
print(f"    líneas leídas: {ext.total_lineas} = {n} marcaciones + {ext.num_ignoradas} ignoradas "
      f"+ {ext.num_no_reconocidas} no reconocidas")
comprobar("La conciliación de líneas cuadra (ninguna línea se pierde)", ext.cuadra)
comprobar("No hay líneas no reconocidas", ext.num_no_reconocidas == 0,
          f"{ext.num_no_reconocidas} líneas: revísalas en la app (Cargar PDF)" if ext.num_no_reconocidas else "")
comprobar("Se extrajo al menos una marcación", n > 0)
if n == 0:
    raise SystemExit("No hay marcaciones: no se puede seguir.")
reg0 = ext.registros
comprobar("Los id_registro son 1..n sin huecos ni repetidos", sorted(reg0["id_registro"]) == list(range(1, n + 1)))
comprobar("Todas las fechas y horas se interpretaron", reg0["fecha"].notna().all() and reg0["hora"].notna().all())
empleados = ext.metadatos.get("empleados", [])
comprobar("El PDF es de un solo empleado", len(empleados) <= 1, "; ".join(empleados))
print(f"    empleado: {empleados[0] if empleados else '(no identificado)'}")
print(f"    rango de fechas: {min(reg0['fecha']):%d/%m/%Y} a {max(reg0['fecha']):%d/%m/%Y}")
extra = sorted(set(reg0["tipo_original"]) - set(TIPOS_REGISTRO))
if extra:
    aviso(f"Tipos de registro fuera de las 4 marcaciones (quedan fuera del Grid): {extra}")
otros = sorted(set(reg0["resultado_cat"]) - {"OK", "Fallido", "No puso Ded"})
if otros:
    aviso(f"Resultados distintos de OK / Fallido / No puso Ded: {otros}")

# ----------------------------------------------------------------------------
# 3. Limpieza y validación (reglas por defecto de config.py)
# ----------------------------------------------------------------------------
titulo("3. Limpieza y validación")
df = limpiar(reg0, REGLA_POR_EVENTO)
val = validar(df, REGLA_POR_EVENTO)
r = val.resumen
comprobar("La limpieza no cambia el número de registros", len(df) == n)
comprobar("Cada registro quedó en exactamente una situación", val.cuadra, str(r["situaciones"]))
comprobar("Las situaciones suman el total", sum(r["situaciones"].values()) == n)

dups = df[df["duplicado"]]
ids_dup_ok = all((not nulo(o)) and o < i and not df.loc[df["id_registro"] == o, "duplicado"].iloc[0]
                 for i, o in zip(dups["id_registro"], dups["id_original"]))
comprobar("Cada duplicado apunta a un registro anterior que no es duplicado", ids_dup_ok)
sel = df[df["seleccionada"]]
comprobar("Todo registro elegido para el Grid es candidato válido", bool(df.loc[df["seleccionada"], "es_candidato"].all()))
comprobar("Solo una marcación elegida por fecha y evento", not sel.duplicated(["fecha", "evento"]).any())
comprobar("Ninguna marcación fallida o sin dedo llegó al Grid",
          not sel["estado"].isin([ESTADO_FALLIDO, ESTADO_SIN_DEDO]).any())
cand = df[df["es_candidato"]]
n_pares = len(cand.drop_duplicates(["fecha", "evento"]))
comprobar("Marcaciones en el Grid = pares (fecha, evento) con alguna válida", len(sel) == n_pares == r["en_grid"],
          f"{len(sel)} / {n_pares} / {r['en_grid']}")

# ----------------------------------------------------------------------------
# 4. Grid
# ----------------------------------------------------------------------------
titulo("4. Grid de jornadas")
grid = construir_grid(df, val)
comprobar("Cada fecha aparece una sola vez", grid["fecha"].is_unique)
comprobar("El Grid está ordenado por fecha", grid["fecha"].is_monotonic_increasing)
comprobar("Filas = días con registros + días laborables sin registros",
          len(grid) == r["dias_con_registros"] + r["fechas_sin_registros"],
          f"{len(grid)} = {r['dias_con_registros']} + {r['fechas_sin_registros']}")
comprobar("Todo día con registros aparece en el Grid", set(df["fecha"]) <= set(grid["fecha"]))
comprobar("Celdas con hora en el Grid = marcaciones elegidas", int(grid[EVENTOS].notna().sum().sum()) == r["en_grid"])

por_id = df.set_index("id_registro")
rastreo_ok = True
for fila in grid.to_dict("records"):
    for evento in EVENTOS:
        hora, rid = fila[evento], fila[COLUMNA_ID[evento]]
        if nulo(hora):
            rastreo_ok &= nulo(rid)
        else:
            rastreo_ok &= (not nulo(rid)) and por_id.loc[rid, "hora"] == hora \
                and por_id.loc[rid, "fecha"] == fila["fecha"] and por_id.loc[rid, "evento"] == evento
comprobar("Cada hora del Grid se rastrea hasta su registro original (id, fecha, evento y hora)", bool(rastreo_ok))
sin_reg = grid[grid["estado_dia"] == "Sin registros"]
comprobar("Los días sin registros no tienen ninguna hora inventada", sin_reg[EVENTOS].isna().all().all())
fines = [f for f in grid["fecha"] if f.weekday() >= 5 and f not in set(df["fecha"])]
comprobar("No se marcó como 'sin registros' ningún sábado o domingo", not fines)

# ----------------------------------------------------------------------------
# 5. Tiempo posterior a las 16:30
# ----------------------------------------------------------------------------
titulo("5. Cálculo del tiempo posterior")
horas = calcular_horas(grid, val)
h, d = horas.resumen, horas.dias
comprobar("Una fila por jornada con registros", len(d) == r["dias_con_registros"] and d["fecha"].is_unique)
comprobar("Definitivas + no definitivas + sin salida = jornadas",
          h["dias_definitivos"] + h["dias_no_definitivos"] + h["dias_sin_salida"] == len(d),
          f"{h['dias_definitivos']} + {h['dias_no_definitivos']} + {h['dias_sin_salida']} = {len(d)}")
dd = d.set_index("fecha")
g = grid.set_index("fecha")
definitivos = dd[dd["estado_calculo"] == CALC_DEFINITIVO]
comprobar("Todo día definitivo tiene sus 4 marcaciones", bool(g.loc[definitivos.index, EVENTOS].notna().all().all()))
comprobar("Los días sin salida válida no tienen hora de salida",
          bool(g.loc[dd.index[dd["estado_calculo"] == CALC_SIN_SALIDA], "Salida jornada"].isna().all()))
comprobar("Los días sin salida válida no tienen minutos calculados",
          bool(dd.loc[dd["estado_calculo"] == CALC_SIN_SALIDA, ["minutos_definitivos", "minutos_referenciales"]].isna().all().all()))
recalculo = {f: minutos_posteriores(g.loc[f, "Salida jornada"]) for f in definitivos.index}
comprobar("Los minutos de cada día definitivo se repiten calculándolos aparte",
          all(int(definitivos.loc[f, "minutos_definitivos"]) == m for f, m in recalculo.items()))
comprobar("Ningún tiempo es negativo", bool((d[["minutos_definitivos", "minutos_referenciales"]].fillna(0) >= 0).all().all()))
comprobar("Total acumulado = suma de los días definitivos", h["total_minutos"] == sum(recalculo.values()),
          f"{h['total_texto']} ({h['total_minutos']} min)")
comprobar("El acumulado de la última fila = total", int(d["acumulado_minutos"].iloc[-1]) == h["total_minutos"])
comprobar("El acumulado nunca baja", bool(d["acumulado_minutos"].astype("int64").is_monotonic_increasing))

# ----------------------------------------------------------------------------
# 6. Las reglas primera/última nunca pierden información
# ----------------------------------------------------------------------------
titulo("6. Las 16 combinaciones de reglas primera/última")
tipos = list(TIPOS_REGISTRO)
constantes = set()
todo_bien = True
for combo in itertools.product(["primera", "ultima"], repeat=4):
    reglas = dict(zip(tipos, combo))
    dfx = limpiar(reg0, reglas)
    vx = validar(dfx, reglas)
    gx = construir_grid(dfx, vx)
    hx = calcular_horas(gx, vx)
    todo_bien &= (len(dfx) == n and vx.cuadra and len(gx) == len(grid)
                  and vx.resumen["en_grid"] == r["en_grid"]
                  and hx.resumen["dias_definitivos"] + hx.resumen["dias_no_definitivos"] + hx.resumen["dias_sin_salida"] == len(hx.dias))
    constantes.add((vx.resumen["dias_incompletos"], vx.resumen["duplicadas"], vx.resumen["fallidas"]))
comprobar("Con cualquier regla: mismo número de registros, de fechas y de marcaciones en el Grid; todo cuadra", todo_bien)
comprobar("Incompletas, duplicadas y fallidas no dependen de la regla", len(constantes) == 1, str(constantes))

# ----------------------------------------------------------------------------
# 7. Excel
# ----------------------------------------------------------------------------
titulo("7. Archivo Excel")
datos = generar_excel(df, val, grid, horas, REGLA_POR_EVENTO, ruta.name)
wb = load_workbook(io.BytesIO(datos))
esperadas = ["GRID GENERAL", "MARCACIONES ORIGINALES", "DUPLICADOS", "MARCACIONES FALLIDAS",
             "HORAS ADICIONALES", "OBSERVACIONES"]
comprobar("El libro tiene las 6 hojas, en orden", wb.sheetnames == esperadas, str(wb.sheetnames))
filas = lambda nombre: int(wb[nombre].auto_filter.ref.split(":")[1].lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")) - FILA_ENCABEZADO
esperado = dict(resumen_hojas(df, val, grid, horas))
for nombre in esperadas:
    comprobar(f"Hoja {nombre}: {esperado[nombre]} filas", filas(nombre) == esperado[nombre] or (esperado[nombre] == 0 and filas(nombre) == 0),
              f"en el archivo: {filas(nombre)}")
for nombre in esperadas:
    ws_n = wb[nombre]
    comprobar(f"Hoja {nombre}: tiene el logotipo y la tabla empieza en la fila {FILA_ENCABEZADO}",
              len(ws_n._images) == 1 and ws_n.cell(row=FILA_ENCABEZADO, column=1).value is not None
              and str(ws_n["C1"].value) == "TIMEGRID BETH")
comprobar("MARCACIONES ORIGINALES tiene TODAS las marcaciones", esperado["MARCACIONES ORIGINALES"] == n)
ids_excel = [f[0] for f in wb["MARCACIONES ORIGINALES"].iter_rows(min_row=FILA_ENCABEZADO + 1, max_row=FILA_ENCABEZADO + n, values_only=True)]
comprobar("Sus ID son 1..n", ids_excel == list(range(1, n + 1)))
comprobar("DUPLICADOS = marcaciones duplicadas", esperado["DUPLICADOS"] == r["duplicadas"])
comprobar("MARCACIONES FALLIDAS = fallidas + «No puso Ded»", esperado["MARCACIONES FALLIDAS"] == r["fallidas"] + r["sin_dedo"])
comprobar("OBSERVACIONES = novedades detectadas", esperado["OBSERVACIONES"] == len(val.novedades))
ws_h = wb["HORAS ADICIONALES"]
fila_total = FILA_ENCABEZADO + len(d) + 2
comprobar("HORAS ADICIONALES: el total es una fórmula de Excel",
          str(ws_h.cell(row=fila_total, column=5).value).startswith(f"=SUM(E{FILA_ENCABEZADO + 1}:E"), str(ws_h.cell(row=fila_total, column=5).value))
horas_validas = set(zip(df.loc[df["es_candidato"], "fecha"], df.loc[df["es_candidato"], "hora"]))
ws_g = wb["GRID GENERAL"]
inventadas = 0
for fila in ws_g.iter_rows(min_row=FILA_ENCABEZADO + 1, max_row=FILA_ENCABEZADO + len(grid), values_only=True):
    for celda in fila[2:6]:
        if celda is not None and (fila[0].date(), celda) not in horas_validas:
            inventadas += 1
comprobar("Ninguna hora del Excel es ajena al PDF (ninguna inventada)", inventadas == 0, f"{inventadas} horas no están en el PDF")
print(f"    tamaño del archivo: {len(datos) / 1024:.0f} KB")

# ----------------------------------------------------------------------------
# 8. Cifras para comparar con la aplicación
# ----------------------------------------------------------------------------
titulo("8. Cifras (deben coincidir con las tarjetas de la aplicación)")
cifras = [
    ("Total de días procesados (Dashboard)", r["dias_con_registros"]),
    ("Total de marcaciones extraídas", r["total_registros"]),
    ("Marcaciones correctas", r["validas"]),
    ("Marcaciones duplicadas", r["duplicadas"]),
    ("Marcaciones fallidas (Fallido + No puso Ded)", r["fallidas"] + r["sin_dedo"]),
    ("Jornadas incompletas", r["dias_incompletos"]),
    ("Días laborables sin registros", r["fechas_sin_registros"]),
    ("Fechas en el Grid", len(grid)),
    ("Marcaciones en el Grid", r["en_grid"]),
    ("Días con más de una marcación válida", r["dias_multiples_validas"]),
    ("Días con horario inconsistente", r["dias_inconsistentes"]),
    ("Jornadas con cálculo definitivo", h["dias_definitivos"]),
    ("Jornadas no definitivas", h["dias_no_definitivos"]),
    ("Jornadas sin salida válida", h["dias_sin_salida"]),
    ("Tiempo posterior acumulado (definitivo)", f"{h['total_texto']}  ({h['total_minutos']} min)"),
    ("Referencial, no sumado", h["referencial_texto"]),
]
for etiqueta, valor in cifras:
    print(f"    {etiqueta:<48}{valor}")
print("    Situaciones:", r["situaciones"])

# ----------------------------------------------------------------------------
# 9. Casos para revisar a mano
# ----------------------------------------------------------------------------
titulo("9. Casos para revisar a mano (decisiones que dependen de ti)")
mult = val.novedades[val.novedades["tipo"] == "Más de una marcación válida"]
solo_salida = mult[mult["detalle"].str.startswith("Salida jornada")]
print(f"    {len(mult)} eventos con más de una marcación válida; {len(solo_salida)} son de la salida de la jornada.")
for f in solo_salida.head(15).itertuples():
    print(f"      {f.fecha:%d/%m/%Y}  {f.detalle.split('. Según')[0]}")
if len(solo_salida) > 15:
    print(f"      ... y {len(solo_salida) - 15} más (ver la hoja OBSERVACIONES del Excel)")
inc = val.novedades[val.novedades["tipo"] == "Horario inconsistente"]
print(f"    {len(inc)} días con horarios inconsistentes." + ("" if inc.empty else " Primeros:"))
for f in inc.head(10).itertuples():
    print(f"      {f.fecha:%d/%m/%Y}  {f.detalle}")

# ----------------------------------------------------------------------------
# Resultado final
# ----------------------------------------------------------------------------
titulo("RESULTADO")
print(f"  Tiempo total de la verificación: {time.perf_counter() - t0:.1f} s")
if avisos:
    print(f"  Avisos ({len(avisos)}): no son errores, pero conviene revisarlos.")
if fallos:
    print(f"\n  ✘ {len(fallos)} COMPROBACIÓN(ES) FALLARON:")
    for f in fallos:
        print(f"     - {f}")
    sys.exit(1)
print("  ✔ TODAS LAS COMPROBACIONES PASARON")
