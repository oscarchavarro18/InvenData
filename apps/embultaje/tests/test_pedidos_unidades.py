"""Pedidos y alistamiento en la unidad de cada producto: paquetes enteros, kilos con
decimales (RF-32 a RF-34, RF-04)."""

from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.embultaje import servicios as emb
from apps.embultaje.servicios import EmbultajeInvalido
from apps.inventario.servicios import registrar_movimiento


@pytest.fixture
def paquetes_en_bodega(producto_paquete, lote_de, gerente, bodega):
    lote = lote_de(producto_paquete)
    registrar_movimiento(
        lote=lote,
        tipo="INVENTARIO_INICIAL",
        cantidad="40",
        usuario=gerente,
        ubicacion_destino=bodega,
    )
    return lote


@pytest.fixture
def pedido_paquetes(cliente, jefe_bodega):
    return emb.crear_pedido(cliente=cliente, fecha=timezone.localdate(), usuario=jefe_bodega)


def test_un_pedido_pide_paquetes_enteros(pedido_paquetes, producto_paquete, jefe_bodega):
    with pytest.raises(EmbultajeInvalido, match="unidades enteras"):
        emb.agregar_linea(
            pedido=pedido_paquetes,
            producto=producto_paquete,
            cantidad_solicitada="2.5",
            usuario=jefe_bodega,
        )
    linea = emb.agregar_linea(
        pedido=pedido_paquetes,
        producto=producto_paquete,
        cantidad_solicitada="12",
        usuario=jefe_bodega,
    )
    assert linea.cantidad_solicitada == Decimal("12")


def test_fifo_alista_paquetes_y_la_asignacion_no_los_parte(
    pedido_paquetes, producto_paquete, paquetes_en_bodega, bodega, jefe_bodega
):
    linea = emb.agregar_linea(
        pedido=pedido_paquetes,
        producto=producto_paquete,
        cantidad_solicitada="12",
        usuario=jefe_bodega,
    )
    with pytest.raises(EmbultajeInvalido, match="unidades enteras"):
        emb.asignar_lote(
            linea=linea,
            lote=paquetes_en_bodega,
            ubicacion=bodega,
            cantidad="1.5",
            usuario=jefe_bodega,
        )
    (detalle,) = emb.sugerir_fifo(linea=linea, usuario=jefe_bodega)
    assert detalle.cantidad == Decimal("12")


def test_lo_que_falta_se_explica_en_paquetes(
    pedido_paquetes, producto_paquete, paquetes_en_bodega, bodega, jefe_bodega
):
    linea = emb.agregar_linea(
        pedido=pedido_paquetes,
        producto=producto_paquete,
        cantidad_solicitada="5",
        usuario=jefe_bodega,
    )
    with pytest.raises(EmbultajeInvalido, match="solo le faltan 5 paquetes"):
        emb.asignar_lote(
            linea=linea,
            lote=paquetes_en_bodega,
            ubicacion=bodega,
            cantidad="6",
            usuario=jefe_bodega,
        )


def test_el_pedido_muestra_cada_linea_en_su_unidad(
    client, jefe_bodega, pedido_paquetes, producto_paquete, paquetes_en_bodega
):
    emb.agregar_linea(
        pedido=pedido_paquetes,
        producto=producto_paquete,
        cantidad_solicitada="12",
        usuario=jefe_bodega,
    )
    client.force_login(jefe_bodega)
    contenido = client.get(
        reverse("embultaje:pedido_detalle", args=[pedido_paquetes.pk])
    ).content.decode()
    assert "12 paquetes" in contenido
    assert "L-PAQ-01 · Cuarto de sostenimiento · 40 paquetes (sugerido FIFO)" in contenido
    assert 'data-conteo-unidad="cantidad_solicitada"' in contenido


def test_la_pantalla_rechaza_pedir_paquetes_partidos(
    client, jefe_bodega, pedido_paquetes, producto_paquete
):
    client.force_login(jefe_bodega)
    url = reverse("embultaje:linea_agregar", args=[pedido_paquetes.pk])
    respuesta = client.post(
        url, {"producto": producto_paquete.pk, "cantidad_solicitada": "2.5"}, follow=True
    )
    assert any("unidades enteras" in str(m) for m in respuesta.context["messages"])
    assert not pedido_paquetes.lineas.exists()


def test_solo_quien_opera_la_bodega_arma_pedidos(
    client, consulta, pedido_paquetes, producto_paquete
):
    client.force_login(consulta)
    url = reverse("embultaje:linea_agregar", args=[pedido_paquetes.pk])
    assert (
        client.post(url, {"producto": producto_paquete.pk, "cantidad_solicitada": "2"}).status_code
        == 403
    )
