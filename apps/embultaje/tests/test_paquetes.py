"""Solo se embultan productos por kilo: lo que va por paquete no se embulta (RN-23, RF-04)."""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.embultaje.servicios import EmbultajeInvalido, registrar_embultaje
from apps.inventario.servicios import existencia_de, registrar_movimiento


@pytest.fixture
def paquetes(producto_paquete, lote_de, gerente, bodega):
    lote = lote_de(producto_paquete)
    registrar_movimiento(
        lote=lote,
        tipo="INVENTARIO_INICIAL",
        cantidad="40",
        usuario=gerente,
        ubicacion_destino=bodega,
    )
    return lote


def test_un_lote_de_paquetes_no_se_embulta(paquetes, bodega, zona_bultos, jefe_bodega):
    with pytest.raises(EmbultajeInvalido, match="solo se embultan productos por kilo"):
        registrar_embultaje(
            lote=paquetes,
            ubicacion_origen=bodega,
            ubicacion_destino=zona_bultos,
            usuario=jefe_bodega,
            total_kilos="40",
        )
    assert existencia_de(paquetes, bodega) == Decimal("40")


def test_la_pantalla_de_embultar_no_abre_para_paquetes(client, jefe_bodega, paquetes, bodega):
    client.force_login(jefe_bodega)
    url = reverse("embultaje:registro_crear", args=[paquetes.pk, bodega.pk])
    respuesta = client.get(url, follow=True)
    assert respuesta.redirect_chain[-1][0] == reverse("inventario:existencias")
    assert any("va por paquete" in str(m) for m in respuesta.context["messages"])


def test_los_kilos_se_siguen_embultando(embultar):
    assert embultar(total_kilos="10").total_kilos == Decimal("10.00")
