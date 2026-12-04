"""Ajustes y conteos en la unidad de cada producto (RF-50 a RF-53, RF-04)."""

from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.conteo.servicios import registrar_conteo
from apps.inventario.servicios import existencia_de, registrar_movimiento
from apps.puntoventa.servicios import existencia_pdv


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


def ajuste(cantidad, **extra):
    return {
        "sentido": "SALIDA",
        "cantidad": cantidad,
        "motivo": "PERDIDA",
        "observacion": "Paquetes rotos",
        **extra,
    }


def test_el_ajuste_de_bodega_pide_paquetes_enteros(client, gerente, paquetes, bodega):
    client.force_login(gerente)
    url = reverse("conteo:ajuste_bodega", args=[paquetes.pk, bodega.pk])
    pantalla = client.get(url)
    assert pantalla.context["form"].fields["cantidad"].label == "Cantidad (paquetes)"
    assert "40 paquetes" in pantalla.content.decode()
    respuesta = client.post(url, ajuste("1.5"))
    assert "unidades enteras" in respuesta.context["form"].errors["cantidad"][0]
    client.post(url, ajuste("2"))
    assert existencia_de(paquetes, bodega) == Decimal("38")


def test_el_ajuste_del_punto_pide_paquetes_enteros(client, gerente, punto_venta, producto_paquete):
    client.force_login(gerente)
    url = f"{reverse('conteo:ajuste_pdv')}?ubicacion={punto_venta.pk}"
    sobrante = ajuste("1.5", producto=producto_paquete.pk, sentido="ENTRADA", motivo="SOBRANTE")
    respuesta = client.post(url, sobrante)
    assert "unidades enteras" in respuesta.context["form"].errors["cantidad"][0]
    client.post(url, {**sobrante, "cantidad": "3"})
    assert existencia_pdv(producto_paquete, punto_venta) == Decimal("3")


def test_solo_el_gerente_ajusta(client, jefe_bodega, paquetes, bodega):
    client.force_login(jefe_bodega)
    url = reverse("conteo:ajuste_bodega", args=[paquetes.pk, bodega.pk])
    assert client.post(url, ajuste("2")).status_code == 403
    assert existencia_de(paquetes, bodega) == Decimal("40")


def test_el_conteo_compara_con_el_sistema_en_su_unidad(
    client, jefe_bodega, paquetes, bodega, producto_paquete
):
    conteo = registrar_conteo(
        ubicacion=bodega,
        fecha=timezone.localdate(),
        lineas=[{"producto": producto_paquete, "cantidad_bultos": 4}],
        usuario=jefe_bodega,
    )
    client.force_login(jefe_bodega)
    contenido = client.get(reverse("conteo:conteo_detalle", args=[conteo.pk])).content.decode()
    assert "40 paquetes" in contenido
