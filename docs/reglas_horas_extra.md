# TIMEGRID BETH — Reglas aplicadas al cálculo de horas suplementarias y extraordinarias

Módulo: `modules/horas_extra.py` · Régimen: **Código del Trabajo del Ecuador**
Texto consultado: Código del Trabajo publicado por el Ministerio del Trabajo
(https://www.trabajo.gob.ec/wp-content/uploads/2024/01/CODIGO_DEL_TRABAJO-CT.pdf),
última reforma registrada en ese documento: Suplemento del Registro Oficial 309, 12-V-2023.
Fecha de revisión: diciembre de 2026.

> Este documento describe lo que hace el programa. No es asesoría legal. Las situaciones que
> dependen de información que el PDF no contiene quedan señaladas «para revisión».

---

## 1. Normas usadas

| Norma | Contenido usado por el programa |
|---|---|
| Art. 47 CT | Jornada máxima: 8 horas diarias y 40 semanales. |
| Art. 49 CT | Jornada nocturna: 19:00 a 06:00, con 25 % de recargo. *Solo se informa (ver §6).* |
| Art. 50 CT | Sábados y domingos son días de descanso forzoso. |
| Art. 55 num. 1 CT | Las horas suplementarias no pueden exceder 4 en un día ni 12 en la semana. |
| Art. 55 num. 2 CT | Suplementarias durante el día o hasta las 24:00: 50 % de recargo; entre 24:00 y 06:00: 100 %. Base: la hora de trabajo diurno. |
| Art. 55 num. 4 CT | El trabajo del sábado o domingo se paga con 100 % de recargo. |
| Art. 55 (inciso inicial) CT | Las horas suplementarias requieren convenio escrito y autorización del inspector del trabajo. |
| Art. 57 CT | La jornada puede dividirse con un descanso de 30 minutos a 2 horas tras las primeras 4 horas. |
| Art. 65 CT | Días de descanso obligatorio (feriados). |

## 2. Definiciones del programa

- **Tiempo trabajado del día** = (Salida jornada − Ingreso) − (Entrada almuerzo − Salida almuerzo).
  - Se usan las **marcaciones reales**: no se asume la hora de almuerzo de 12:00–13:00.
  - En días de descanso, si no hay marcaciones de almuerzo, **no se descuenta** nada.
- **Día laborable** (lunes a viernes que no es feriado ni suspensión): las horas que exceden la
  jornada máxima de **8 horas efectivas** (art. 47) son **horas suplementarias** (art. 55).
- **Día de descanso** (sábado, domingo, feriado, día trasladado, suspensión no recuperable) cuyo
  tipo está marcado en la página *Calendario* como «cuenta para extras»: **todas** las horas
  trabajadas son **horas extraordinarias** con 100 % de recargo (art. 55 num. 4).
- **Tiempo después de las 16:30** (módulo `overtime.py`): es solo una medida de permanencia.
  **No** es una clasificación legal y no se usa para pagar.

## 3. Reglas de cálculo

1. **Cuáles minutos son suplementarios.** Se recorre el día en orden cronológico; los minutos que
   se trabajan después de completar 480 minutos efectivos son los suplementarios.
2. **Recargo de cada minuto suplementario** según la hora del reloj en que ocurre:
   06:00–24:00 → 50 %; 00:00–06:00 → 100 % (art. 55 num. 2).
3. **Horas extraordinarias** en días de descanso incluidos: 100 % (art. 55 num. 4).
4. **Valor de la hora** = remuneración mensual vigente en esa fecha ÷ **240**.
5. **Valor de cada tramo** = horas × valor hora × (1 + recargo).
6. **Remuneración**: la registrada en la página *Remuneraciones* con la fecha «vigente desde» más
   reciente que no sea posterior al día calculado.
7. **Límites** (art. 55 num. 1): si un día supera 4 h suplementarias o una semana (lunes a
   domingo) supera 12 h, la jornada se **marca para revisión**, pero las horas **sí se calculan**:
   el límite restringe al empleador, no anula el derecho a cobrar lo trabajado.
8. **Redondeo diario** (decisión del usuario, diciembre de 2026; `modules/redondeo.py`):
   se redondea a **2 decimales** el **importe diario de cada concepto** (suplementarias 50 %,
   suplementarias 100 %, extraordinarias 100 %). Regla: si el **tercer decimal es ≥ 5**, se
   sube el segundo; si es **< 5**, se mantiene (`Decimal.quantize(..., ROUND_HALF_UP)`; no se usa
   `round()` de Python, que aplica redondeo bancario: `round(0.125, 2)` da 0.12).
   Orden del cálculo:
   1. Horas reales trabajadas del día, **conservando los minutos** (no se redondean).
   2. Importe exacto de cada concepto = minutos ÷ 60 × valor hora × (1 + recargo).
   3. **Importe diario de cada concepto redondeado a 2 decimales** ◄ único punto de redondeo.
   4. Valor del día = suma de sus importes redondeados.
   5. **Total mensual** de cada concepto = **suma de los importes diarios ya redondeados**
      (no se vuelve a redondear); total del mes = suma de los conceptos.
   El importe exacto se conserva solo como referencia para auditar la diferencia por redondeo.
9. **Estado de la liquidación mensual**: *Completa*; *Parcial* (hay jornadas del mes en revisión
   que no están incluidas); *Incompleta* (hay jornadas calculadas sin remuneración registrada).
   Un mes sin ninguna jornada calculada no tiene total (celda vacía, no 0).
10. **Días laborables sin marcaciones de almuerzo**: quedan «Requiere revisión» y no se calculan
    (decisión del usuario, diciembre de 2026: no se asume ninguna hora de descanso).

## 4. Decisiones que la ley no fija y que el programa deja configurables

| Parámetro | Valor por defecto | Por qué |
|---|---|---|
| Divisor de la hora (240) | 240 | No aparece en el texto del Código; es el criterio que usa el Ministerio del Trabajo (240 h/mes). |
| Umbral diario de suplementarias | 480 min | Art. 47. Si la jornada pactada fuera menor, el criterio debe revisarse. |
| Feriados con 100 % | Sí | El num. 4 del art. 55 menciona sábado y domingo; los feriados son descanso obligatorio (art. 65) y el Ministerio del Trabajo aplica el mismo 100 %. |
| Suspensión recuperable | No cuenta | Ese tiempo se compensa con horas en otros días (decretos 226 de 2024 y 598 de 2025). |

## 5. Jornadas que NO se calculan (quedan «Requiere revisión»)

- Jornada incompleta: falta Ingreso o Salida; en día laborable falta cualquiera de las 4
  marcaciones; o el almuerzo está a medias.
- Más de una marcación válida para un mismo evento (ambigüedad).
- Horarios inconsistentes (una marcación anterior a la previa).
- Jornada que cruza la medianoche (salida anterior al ingreso).
- Sin remuneración registrada para la fecha: se calculan las horas, pero no los valores.

## 6. Información que el PDF no contiene (siempre para revisión)

- **Autorización** de las horas suplementarias (convenio escrito / inspector del trabajo).
- **Régimen laboral real** del trabajador. Este módulo aplica el Código del Trabajo; los
  servidores públicos sujetos a la LOSEP tienen reglas propias **no implementadas**.
- **Recargo nocturno** (art. 49, 25 %): el programa **informa** los minutos trabajados entre
  19:00 y 06:00, pero no los paga, porque depende de si la jornada pactada es nocturna.
- **Descanso de almuerzo menor a 30 minutos** (art. 57): se informa; se usa el tiempo real marcado.
- **Acuerdos ministeriales de jornadas especiales** (p. ej., MDT-2026-046, desde febrero de 2026)
  que cambian cuándo se pagan los recargos para empresas que los adopten: **no aplicados**.
