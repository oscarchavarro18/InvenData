"""Una transformación solo trabaja con productos por kilo: el balance compara kilos con kilos
(RF-23, RF-24, RF-04)."""

import pytest
from django.urls import reverse

from apps.transformacion.servicios import TransformacionInvalida, confirmar_orden


def test_un_derivado_no_puede_ir_por_paquete(orden, derivado, producto_paquete, jefe_bodega):
    with pytest.raises(TransformacionInvalida, match="solo produce productos por kilo"):
        confirmar_orden(
            orden=orden, derivados=[derivado("36", producto=producto_paquete)], usuario=jefe_bodega
        )
    orden.refresh_from_db()
    assert orden.estado == "BORRADOR"


def test_el_formulario_solo_ofrece_derivados_por_kilo(client, jefe_bodega, orden, producto_paquete):
    client.force_login(jefe_bodega)
    contenido = client.get(
        reverse("transformacion:orden_detalle", args=[orden.pk])
    ).content.decode()
    assert "Pechuga" in contenido
    assert producto_paquete.nombre not in contenido
