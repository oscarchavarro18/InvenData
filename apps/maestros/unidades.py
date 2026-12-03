"""Unidades de medida de los productos: cómo se cuentan, se validan y se muestran.

Cada producto vive en la unidad con la que se creó (RF-04): su existencia, sus movimientos, sus
ventas y sus reportes están en esa unidad, sin conversiones escondidas. Hay dos:

- Kilogramo: admite dos decimales y tiene procesos con merma (pesaje en la recepción,
  transformación y embultaje). Media libra se registra como 0,50 kg.
- Paquete: se cuenta en unidades enteras y no tiene merma. No se pesa, no se transforma ni se
  embulta: a la gerencia solo le interesa cuántos paquetes hay.

Este módulo es el único que conoce esas reglas. Servicios, formularios, pantallas y reportes
lo consultan, y así el sistema trata cada producto igual en todas partes.
"""

from collections import OrderedDict
from decimal import ROUND_HALF_UP, Decimal

from apps.maestros.models import UnidadMedida

DOS_DECIMALES = Decimal("0.01")
UNO = Decimal("1")

# Orden fijo en que se presentan los totales de varias unidades.
ORDEN = (UnidadMedida.KG, UnidadMedida.PAQUETE)
SIMBOLO = {UnidadMedida.KG: "kg", UnidadMedida.PAQUETE: "paquetes"}


def unidad_de(producto_o_unidad):
    """Acepta un producto, un lote (o algo con `.producto`) o directamente el código."""
    if isinstance(producto_o_unidad, str):
        return producto_o_unidad
    producto = getattr(producto_o_unidad, "producto", producto_o_unidad)
    return producto.unidad_medida


def es_entera(unidad):
    """Verdadero si la unidad se cuenta en enteros (paquetes)."""
    return unidad_de(unidad) == UnidadMedida.PAQUETE


def admite_merma(unidad):
    """Verdadero si el producto se pesa y tiene procesos con merma (kilogramo)."""
    return unidad_de(unidad) == UnidadMedida.KG


def decimales(unidad):
    return 0 if es_entera(unidad) else 2


def minimo(unidad):
    """La menor cantidad que se puede registrar: un paquete o un centésimo de kilo."""
    return UNO if es_entera(unidad) else DOS_DECIMALES


def simbolo(unidad):
    """«kg» o «paquetes»: para etiquetas como «Cantidad (paquetes)»."""
    return SIMBOLO[unidad_de(unidad)]


def problema(cantidad, unidad):
    """Mensaje si la cantidad no sirve para la unidad; None si está bien.

    Solo revisa lo propio de la unidad (paquetes enteros). Que sea positiva, con dos decimales
    como máximo y dentro del límite lo revisa cada servicio, como siempre.
    """
    if es_entera(unidad) and Decimal(cantidad) != Decimal(cantidad).to_integral_value():
        return "Los paquetes se cuentan en unidades enteras, sin decimales."
    return None


# --- Presentación ------------------------------------------------------------------


def _miles(entero):
    return f"{entero:,}".replace(",", ".")


def numero(valor, cifras=2, miles=True):
    """Decimal en formato colombiano: coma decimal y punto de miles."""
    valor = Decimal(valor).quantize(UNO.scaleb(-cifras), rounding=ROUND_HALF_UP)
    signo = "-" if valor < 0 else ""
    entero, _, fraccion = f"{abs(valor):.{cifras}f}".partition(".")
    entero = _miles(int(entero)) if miles else entero
    return f"{signo}{entero},{fraccion}" if cifras else f"{signo}{entero}"


def formatear(cantidad, unidad, miles=True):
    """«1.234,50 kg», «20 paquetes» o «1 paquete». Vacío si no hay cantidad."""
    if cantidad is None or cantidad == "":
        return ""
    unidad = unidad_de(unidad)
    if unidad == UnidadMedida.PAQUETE:
        texto = numero(cantidad, 0, miles)
        return f"{texto} {'paquete' if abs(Decimal(cantidad)) == UNO else 'paquetes'}"
    return f"{numero(cantidad, 2, miles)} {SIMBOLO[unidad]}"


def totales(pares):
    """Suma por unidad, primero kilos y luego paquetes: {unidad: total}.

    Recibe pares (unidad, cantidad). Nunca suma cantidades de unidades distintas.
    """
    acumulado = OrderedDict()
    for unidad, cantidad in pares:
        if cantidad:
            acumulado[unidad] = acumulado.get(unidad, Decimal("0")) + Decimal(cantidad)
    return OrderedDict((u, acumulado[u]) for u in ORDEN if u in acumulado)


def formatear_totales(por_unidad, vacio="Sin existencia", miles=True):
    """«1.234,50 kg · 240 paquetes»."""
    if not por_unidad:
        return vacio
    return " · ".join(formatear(total, unidad, miles) for unidad, total in por_unidad.items())
