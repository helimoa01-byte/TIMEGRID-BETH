"""
Regla de redondeo del proyecto (un solo lugar para todo el sistema).

    Se redondea a 2 decimales (centavos) mirando el TERCER decimal:
        tercer decimal ≥ 5  → se sube el segundo decimal      12.345 → 12.35
        tercer decimal < 5  → se mantiene el segundo decimal  12.344 → 12.34
    En la librería `decimal` esta regla se llama ROUND_HALF_UP ("la mitad sube").

Dónde se aplica (decisión del usuario, diciembre de 2026): al IMPORTE DIARIO de cada concepto
(suplementarias 50 %, suplementarias 100 %, extraordinarias 100 %). Las horas y minutos NUNCA
se redondean. El total mensual es la suma de los importes diarios ya redondeados.

Por qué NO se usa round() de Python:
    round(0.125, 2) -> 0.12   Python usa "redondeo bancario": el 5 va al número PAR
    round(2.675, 2) -> 2.67   y además 2.675 no existe exacto en binario (es 2.67499999...)
    redondear(Decimal("0.125")) -> 0.13   ✔ la regla pedida
"""

from decimal import ROUND_HALF_UP, Decimal

import pandas as pd

CENTAVO = Decimal("0.01")


def redondear(valor, paso: Decimal = CENTAVO) -> Decimal | None:
    """
    Aplica la regla a `valor`. None (o vacío) se respeta: no hay importe que redondear.
    quantize(paso) deja el número con los decimales de `paso` (0.01 → 2 decimales).
    """
    if valor is None or (not isinstance(valor, Decimal) and pd.isna(valor)):
        return None
    if not isinstance(valor, Decimal):
        valor = Decimal(str(valor))          # str() evita arrastrar el error binario de un float
    return valor.quantize(paso, rounding=ROUND_HALF_UP)
