# TIMEGRID BETH

**Sistema inteligente de extracción y análisis de marcaciones laborales.**

TIMEGRID BETH lee reportes PDF de marcaciones de asistencia (uno por trabajador), organiza las
marcaciones en un Grid por trabajador y fecha, detecta novedades (duplicados, marcaciones fallidas,
jornadas incompletas), calcula las horas suplementarias y extraordinarias según el **Código del
Trabajo del Ecuador** y genera la liquidación mensual exportable a Excel.

> ⚠️ **Privacidad.** Este repositorio contiene **solo el código**. Los PDF de asistencia, las
> remuneraciones y los Excel generados son datos personales y **no se publican** (ver
> [Datos y privacidad](#datos-y-privacidad)).

---

## Funcionalidades

| Módulo | Qué hace |
|---|---|
| **Carga de PDF** | Carga simultánea de 8 a 10 reportes (uno por trabajador). Cada PDF se procesa por separado; detecta archivos repetidos, dañados o escaneados (que requieren OCR). |
| **Identificación de trabajadores** | Separa las marcaciones por `(código del trabajador, fecha)`: las personas nunca se mezclan, aunque hayan marcado el mismo día. |
| **Grid de jornadas** | Una fila por trabajador y fecha: Ingreso, Salida almuerzo, Entrada almuerzo, Salida jornada, horas trabajadas, horas extra, remuneración y valor del día. No inventa horarios. |
| **Validación** | Duplicados, marcaciones fallidas, jornadas incompletas, fechas sin registros, horarios inconsistentes y eventos con varias marcaciones válidas (regla primera/última configurable). |
| **Año y mes** | Consulta cualquier período disponible sin perder el resto del lote. |
| **Calendario** | Sábados, domingos, feriados nacionales y locales de Ecuador, días trasladados y suspensiones por decreto (2024–2026). Permite elegir qué tipos de día cuentan y ajustar fechas concretas. |
| **Remuneraciones** | Registro de la remuneración mensual de cada trabajador, con historial y fecha de vigencia (SQLite). |
| **Horas extraordinarias** | Suplementarias (tiempo efectivo sobre 8 h en días laborables: 50 % / 100 %) y extraordinarias (días de descanso: 100 %). Reglas y artículos en [`docs/reglas_horas_extra.md`](docs/reglas_horas_extra.md). |
| **Redondeo diario** | El importe diario de cada concepto se redondea a 2 decimales (tercer decimal ≥ 5 sube; < 5 se mantiene). El total mensual es la suma de los importes diarios. |
| **Dashboard** | Tarjetas e indicadores, distribución de marcaciones, novedades, tiempo posterior a las 16:30 y horas extra por mes. |
| **Exportación a Excel** | Libro de 8 hojas: Grid, marcaciones originales, duplicados, fallidas, horas adicionales, observaciones, horas extra (legal) y liquidación mensual. |

## Tecnologías

- **Python** 3.11 o superior (probado con 3.13 y 3.15)
- **Streamlit** — interfaz web · **CSS personalizado** — estilo *Mentolado Lavender*
- **PyMuPDF** — lectura de PDF · **Pandas** / **NumPy** — procesamiento
- **Streamlit-AgGrid** — tabla interactiva · **Plotly** — gráficos
- **OpenPyXL** — Excel · **SQLite** (incluido en Python) — remuneraciones

## Estructura del proyecto

```
TIMEGRID-BETH/
├── app.py                      ← aplicación (punto de entrada)
├── requirements.txt            ← dependencias con versiones exactas
├── .streamlit/
│   ├── config.toml             ← tema visual
│   └── secrets.toml.example    ← plantilla de secretos (sin valores reales)
├── assets/                     ← estilos (styles.css) y logotipos
├── modules/                    ← un módulo por responsabilidad
│   ├── pdf_reader.py           lectura del PDF
│   ├── data_extractor.py       extracción de marcaciones
│   ├── carga_multiple.py       lote de varios PDF
│   ├── data_cleaner.py         duplicados y regla primera/última
│   ├── validation.py           novedades y estado de cada jornada
│   ├── grid_builder.py         Grid por trabajador y fecha
│   ├── periodos.py             año y mes
│   ├── calendario.py           feriados, fines de semana, traslados
│   ├── remuneraciones.py       registro en SQLite
│   ├── horas_extra.py          cálculo legal
│   ├── redondeo.py             regla de redondeo
│   ├── liquidacion.py          liquidación mensual
│   ├── overtime.py             tiempo posterior a las 16:30
│   ├── consulta.py, charts.py, excel_export.py, despliegue.py, config.py
├── datos/
│   └── calendario_ecuador.csv  ← feriados (datos públicos)
├── docs/reglas_horas_extra.md  ← reglas legales aplicadas y sus fuentes
├── documentos/                 ← aquí van TUS PDF (no se suben a GitHub)
└── resultados/                 ← carpeta para Excel exportados (no se suben)
```

## Instalación

Necesitas **Python 3.11 o superior** ([python.org](https://www.python.org/downloads/)) y, para
descargar desde GitHub, **Git** ([git-scm.com](https://git-scm.com/downloads)).

### Windows (PowerShell)

```powershell
git clone https://github.com/helimoa01-byte/TIMEGRID-BETH.git
cd TIMEGRID-BETH
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> Si PowerShell no permite activar el entorno, ejecuta una vez:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### Linux / macOS

```bash
git clone https://github.com/helimoa01-byte/TIMEGRID-BETH.git
cd TIMEGRID-BETH
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

¿Descargaste el ZIP en lugar de usar `git clone`? Descomprímelo, entra en la carpeta y sigue desde
`python -m venv venv`.

## Ejecución

Con el entorno virtual activado, desde la carpeta del proyecto:

```bash
streamlit run app.py
```

Se abrirá el navegador en `http://localhost:8501`. Para detener la app: `Ctrl + C` en la terminal.

### Uso rápido

1. **Cargar PDF** → selecciona los reportes (de 8 a 10, uno por trabajador).
2. **Remuneraciones** → registra la remuneración mensual de cada trabajador.
3. **Calendario** → revisa qué tipos de día cuentan (y activa el feriado cantonal que corresponda).
4. Elige **trabajador, año y mes** en el menú lateral.
5. **Horas extraordinarias** → liquidación mensual · **Exportar Excel** → descarga el libro.

## Datos y privacidad

TIMEGRID BETH trabaja con **datos personales** (nombres, códigos, horarios y remuneraciones).

| Dato | Dónde queda | ¿Se sube a GitHub? |
|---|---|---|
| PDF de asistencia | Solo en la memoria de la app mientras está abierta (se leen sin guardarse en disco); copias propias en `documentos/` | **No** (`.gitignore`) |
| Remuneraciones | `datos/timegrid.db` (SQLite) | **No** |
| Ajustes manuales del calendario | `datos/ajustes_calculo.csv` | **No** |
| Excel exportados | Donde los descargues | **No** |
| Calendario de feriados | `datos/calendario_ecuador.csv` | Sí (datos públicos) |

**Copia de seguridad:** guarda periódicamente una copia de `datos/timegrid.db` en un lugar seguro;
ahí está el historial de remuneraciones.

## Publicación en línea (Streamlit Community Cloud)

La app puede ejecutarse en [Streamlit Community Cloud](https://streamlit.io/cloud) con este mismo
repositorio (archivo principal: `app.py`; Python **3.13** en *Advanced settings*). Antes de
hacerlo, ten en cuenta:

1. **El disco del servidor es temporal.** Las remuneraciones, el calendario editado y los ajustes
   **se borran** cuando la app se reinicia o se actualiza. Para conservarlos en línea se necesita
   una base de datos externa (no incluida en esta versión).
2. **Un repositorio público produce una app pública.** Cualquiera con el enlace podría abrirla y
   ver lo que otros registraron. Configúrala como **privada** en *Settings → Sharing → "Only specific
   people can view this app"* e invita por correo a quienes deban usarla (entran con Google o con un
   enlace enviado a su correo). Community Cloud permite **una app privada** por cuenta.
3. Los PDF que se cargan **viajan al servidor** del proveedor. Úsala en línea solo con documentos
   que estés autorizado a procesar fuera de tu institución, o con datos de prueba.
4. Agrega en *Settings → Secrets* la línea `TIMEGRID_ALMACENAMIENTO = "temporal"`
   (ver `.streamlit/secrets.toml.example`): la app mostrará avisos en las páginas que guardan datos.

Para el **uso real con datos de trabajadores**, se recomienda ejecutarla **en tu computadora** (o
en un equipo de la institución), donde los datos no salen de la red.

## Reglas legales y limitaciones

- Régimen implementado: **Código del Trabajo**. Los servidores públicos sujetos a la LOSEP tienen
  reglas propias **no implementadas**: confirma el régimen de cada trabajador.
- El PDF no indica si las horas suplementarias fueron **autorizadas** (art. 55): verifícalo aparte.
- Los días laborables sin marcaciones de almuerzo quedan «Requiere revisión» y no se calculan.
- Este sistema es una herramienta de apoyo; **no constituye asesoría legal**.

Detalle completo: [`docs/reglas_horas_extra.md`](docs/reglas_horas_extra.md).
