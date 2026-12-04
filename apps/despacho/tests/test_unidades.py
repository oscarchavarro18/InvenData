"""Despacho y traslados a PDV en la unidad de cada producto: paquetes enteros, kilos con
decimales y totales que no mezclan unidades (RF-35 a RF-44, RF-04)."""

from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.despacho.models import TrasladoPdv
from apps.despacho.servicios import (
    DespachoInvalido,
    aceptar_traslado,
    crear_traslado,
    despachar_pedido,
)
from apps.embultaje import servicios as emb
from apps.embultaje.models import AlistamientoDetalle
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


def enviar(lote, origen, destino, usuario, cantidad):
    return crear_traslado(
        origen=origen,
        destino=destino,
        nombre_entrega="Luis Gómez",
        lineas=[{"lote": lote, "cantidad": cantidad}],
        usuario=usuario,
    )


# --- Traslados a PDV --------------------------------------------------------------


def test_no_se_envian_paquetes_partidos(paquetes, bodega, punto_venta, jefe_bodega):
    with pytest.raises(DespachoInvalido, match="unidades enteras"):
        enviar(paquetes, bodega, punto_venta, jefe_bodega, "2.5")


def test_el_traslado_de_paquetes_llega_en_paquetes(
    paquetes, bodega, punto_venta, jefe_bodega, admin_pdv
):
    traslado = enviar(paquetes, bodega, punto_venta, jefe_bodega, "12")
    (detalle,) = traslado.detalles.all()
    with pytest.raises(DespachoInvalido, match="unidades enteras"):
        aceptar_traslado(
            traslado=traslado,
            usuario=admin_pdv,
            nombre_coincide=True,
            verificadas={detalle.pk: Decimal("11.5")},
        )
    aceptar_traslado(
        traslado=traslado, usuario=admin_pdv, nombre_coincide=True, verificadas={detalle.pk: 12}
    )
    assert existencia_de(paquetes, bodega) == Decimal("28")
    assert existencia_pdv(paquetes.producto, punto_venta) == Decimal("12")


def test_el_faltante_del_origen_se_explica_en_paquetes(paquetes, bodega, punto_venta, jefe_bodega):
    with pytest.raises(DespachoInvalido, match="solo hay 40 paquetes disponibles"):
        enviar(paquetes, bodega, punto_venta, jefe_bodega, "41")


def test_la_verificacion_pide_contar_los_paquetes(
    client, admin_pdv, paquetes, bodega, punto_venta, jefe_bodega
):
    traslado = enviar(paquetes, bodega, punto_venta, jefe_bodega, "12")
    client.force_login(admin_pdv)
    respuesta = client.get(reverse("despacho:traslado_detalle", args=[traslado.pk]))
    (detalle,) = traslado.detalles.all()
    campo = respuesta.context["verificacion"].fields[f"peso_{detalle.pk}"]
    assert campo.label == "Paquetes contados del lote L-PAQ-01 (paquetes)"
    assert campo.decimal_places == 0
    assert "12 paquetes" in respuesta.content.decode()


def test_la_pantalla_de_traslado_rechaza_paquetes_partidos(
    client, jefe_bodega, paquetes, bodega, punto_venta
):
    client.force_login(jefe_bodega)
    url = f"{reverse('despacho:traslado_crear')}?origen={bodega.pk}"
    datos = {
        "ubicacion_origen": bodega.pk,
        "ubicacion_destino": punto_venta.pk,
        "nombre_entrega": "Luis Gómez",
        "form-TOTAL_FORMS": "1",
        "form-INITIAL_FORMS": "0",
        "form-0-candidato": str(paquetes.pk),
        "form-0-cantidad": "2.5",
    }
    respuesta = client.post(url, datos)
    assert "unidades enteras" in respuesta.content.decode()
    assert not TrasladoPdv.objects.exists()


# --- Despacho mayorista -----------------------------------------------------------


def test_el_despacho_carga_paquetes_enteros_y_suma_por_unidad(
    client, paquetes, cliente, producto_paquete, jefe_bodega, gerente
):
    pedido = emb.crear_pedido(cliente=cliente, fecha=timezone.localdate(), usuario=jefe_bodega)
    linea = emb.agregar_linea(
        pedido=pedido, producto=producto_paquete, cantidad_solicitada="10", usuario=jefe_bodega
    )
    emb.sugerir_fifo(linea=linea, usuario=jefe_bodega)
    pedido = emb.marcar_alistado(pedido=pedido, usuario=jefe_bodega)
    alistado = AlistamientoDetalle.objects.get(pedido_linea=linea)

    def despachar(cantidad):
        return despachar_pedido(
            pedido=pedido,
            usuario=jefe_bodega,
            placa_vehiculo="ABC123",
            nombre_conductor="Carlos",
            tipo_documento="REMISION",
            numero_documento="R-9",
            lineas=[{"alistamiento": alistado, "cantidad": cantidad}],
        )

    with pytest.raises(DespachoInvalido, match="unidades enteras"):
        despachar("9.5")
    despacho = despachar("10")
    client.force_login(gerente)
    contenido = client.get(
        reverse("despacho:despacho_detalle", args=[despacho.pk])
    ).content.decode()
    assert contenido.count("10 paquetes") >= 2  # la línea y el total
