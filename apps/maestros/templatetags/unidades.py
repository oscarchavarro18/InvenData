"""Filtros para mostrar cantidades en la unidad de cada producto.

{% load unidades %}
{{ existencia.cantidad|en_unidad:existencia.lote.producto }}   → «20 paquetes»
{{ totales|totales_por_unidad }}                               → «12,50 kg · 20 paquetes»
"""

from decimal import Decimal

from django import template

from apps.maestros import unidades
from apps.maestros.models import UnidadMedida

register = template.Library()


@register.filter
def en_unidad(cantidad, producto_o_unidad):
    if cantidad is None or cantidad == "":
        return "—"
    return unidades.formatear(cantidad, producto_o_unidad)


@register.filter
def simbolo(producto_o_unidad):
    return unidades.simbolo(producto_o_unidad)


@register.filter
def totales_por_unidad(por_unidad, vacio="Sin existencia"):
    return unidades.formatear_totales(por_unidad, vacio)


@register.filter
def cifras_por_unidad(por_unidad):
    """Partes para dibujar cifras grandes por unidad: la primera destaca, las demás acompañan.

    Sin nada que mostrar devuelve un cero en kilos, para que la cifra no quede vacía.
    """
    if not por_unidad:
        por_unidad = {UnidadMedida.KG: Decimal("0")}
    partes = []
    for unidad, total in por_unidad.items():
        cifras = unidades.decimales(unidad)
        simbolo_ = unidades.simbolo(unidad)
        if unidades.es_entera(unidad) and total == 1:
            simbolo_ = "paquete"
        partes.append(
            {
                "valor": unidades.numero(total, cifras),
                "crudo": f"{Decimal(total):.{cifras}f}",
                "decimales": cifras,
                "simbolo": simbolo_,
            }
        )
    return partes
