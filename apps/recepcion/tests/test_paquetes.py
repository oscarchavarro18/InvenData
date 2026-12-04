"""Recepción en la unidad de cada producto: lo que se pesa llega en kilos con pesadas; lo que va
por paquete se declara y se cuenta en paquetes enteros, sin báscula (RF-11 a RF-17)."""

from datetime import date
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse

from apps.inventario.models import Lote
from apps.inventario.servicios import existencia_de
from apps.maestros.models import Proveedor
from apps.recepcion.models import Recepcion
from apps.recepcion.servicios import (
    RecepcionInvalida,
    agregar_linea,
    cantidad_recibida,
    cerrar_documento,
    crear_documento,
    crear_lote_recepcion,
    diferencia_de_linea,
    registrar_conteo_paquetes,
    registrar_pesada,
)

VENCE = date(2027, 6, 30)


@pytest.fixture
def documento(db):
    proveedor = Proveedor.objects.create(
        tipo_documento="NIT", numero_documento="900777888", razon_social="Salsas del Sur"
    )
    return crear_documento(
        proveedor=proveedor,
        tipo_documento="FACTURA",
        numero_documento="F-500",
        fecha=date(2026, 12, 1),
    )


@pytest.fixture
def linea_paquetes(documento, producto_paquete):
    return agregar_linea(documento=documento, producto=producto_paquete, cantidad="24")


@pytest.fixture
def lote_paquetes(linea_paquetes):
    return crear_lote_recepcion(
        linea=linea_paquetes, estado_producto="FRESCO", fecha_vencimiento=VENCE
    )


def contar(lote, usuario, ubicacion, paquetes=24, **cambios):
    datos = {
        "lote": lote,
        "cantidad_paquetes": paquetes,
        "temperatura": Decimal("4"),
        "ubicacion_destino": ubicacion,
        "usuario": usuario,
        **cambios,
    }
    return registrar_conteo_paquetes(**datos)


# --- La factura ------------------------------------------------------------------


def test_la_factura_declara_paquetes_enteros(documento, producto_paquete):
    with pytest.raises(RecepcionInvalida, match="unidades enteras"):
        agregar_linea(documento=documento, producto=producto_paquete, cantidad="2.5")
    assert agregar_linea(documento=documento, producto=producto_paquete, cantidad="24").cantidad


def test_la_factura_declara_kilos_con_decimales(documento, producto):
    assert agregar_linea(documento=documento, producto=producto, cantidad="12.75").cantidad == (
        Decimal("12.75")
    )


# --- Conteo de paquetes -------------------------------------------------------------


def test_los_paquetes_se_cuentan_sin_bascula(lote_paquetes, jefe_bodega, tunel):
    tanda = contar(lote_paquetes, jefe_bodega, tunel)
    assert tanda.es_conteo
    assert (tanda.cantidad_paquetes, tanda.peso_bruto, tanda.peso_neto) == (24, None, None)
    assert tanda.cantidad == Decimal("24")


def test_un_paquete_no_se_pesa(lote_paquetes, jefe_bodega, tunel, sin_embalaje):
    with pytest.raises(RecepcionInvalida, match="se cuenta, no se pesa"):
        registrar_pesada(
            lote=lote_paquetes,
            tipo_embalaje=sin_embalaje,
            cantidad_embalajes=0,
            peso_bruto="3.37",
            temperatura="4",
            ubicacion_destino=tunel,
            usuario=jefe_bodega,
        )


def test_lo_que_se_pesa_no_se_cuenta(linea, jefe_bodega, tunel):
    lote = crear_lote_recepcion(linea=linea, estado_producto="FRESCO", fecha_vencimiento=VENCE)
    with pytest.raises(RecepcionInvalida, match="se pesa"):
        contar(lote, jefe_bodega, tunel)


@pytest.mark.parametrize("paquetes", [0, -3, 2.5, "24", True])
def test_el_conteo_es_un_entero_positivo(lote_paquetes, jefe_bodega, tunel, paquetes):
    with pytest.raises(RecepcionInvalida, match="paquetes"):
        contar(lote_paquetes, jefe_bodega, tunel, paquetes=paquetes)
    assert not Recepcion.objects.exists()


def test_el_conteo_respeta_el_destino(lote_paquetes, jefe_bodega, punto_venta):
    with pytest.raises(RecepcionInvalida, match="no recibe producto"):
        contar(lote_paquetes, jefe_bodega, punto_venta)


def test_la_base_no_admite_una_tanda_mezclada(lote_paquetes, jefe_bodega, tunel, sin_embalaje):
    with pytest.raises(IntegrityError), transaction.atomic():
        Recepcion.objects.create(
            lote=lote_paquetes,
            responsable=jefe_bodega,
            ubicacion_destino=tunel,
            temperatura=Decimal("4"),
            cantidad_paquetes=24,
            tipo_embalaje=sin_embalaje,
            cantidad_embalajes=1,
            peso_bruto=Decimal("3"),
        )


# --- Cierre ------------------------------------------------------------------------


def test_faltantes_y_cierre_en_paquetes(
    documento, linea_paquetes, lote_paquetes, jefe_bodega, tunel, bodega
):
    contar(lote_paquetes, jefe_bodega, tunel, paquetes=20)
    contar(lote_paquetes, jefe_bodega, bodega, paquetes=2)
    assert cantidad_recibida(linea_paquetes) == Decimal("22")
    assert diferencia_de_linea(linea_paquetes) == Decimal("2")  # faltaron dos paquetes

    cerrar_documento(documento=documento, usuario=jefe_bodega)
    linea_paquetes.refresh_from_db()
    assert (linea_paquetes.cantidad_recibida, linea_paquetes.diferencia_kg) == (
        Decimal("22"),
        Decimal("2"),
    )
    lote = Lote.objects.get(pk=lote_paquetes.pk)
    assert existencia_de(lote, tunel) == Decimal("20")
    assert existencia_de(lote, bodega) == Decimal("2")


def test_un_documento_mezcla_kilos_y_paquetes(
    documento, lote_paquetes, producto, jefe_bodega, tunel, canastilla
):
    linea_kg = agregar_linea(documento=documento, producto=producto, cantidad="50")
    lote_kg = crear_lote_recepcion(
        linea=linea_kg, estado_producto="FRESCO", fecha_vencimiento=VENCE
    )
    registrar_pesada(
        lote=lote_kg,
        tipo_embalaje=canastilla,
        cantidad_embalajes=2,
        peso_bruto="52.30",
        temperatura="2",
        ubicacion_destino=tunel,
        usuario=jefe_bodega,
    )
    contar(lote_paquetes, jefe_bodega, tunel)
    cerrar_documento(documento=documento, usuario=jefe_bodega)
    assert existencia_de(lote_kg, tunel) == Decimal("47.30")
    assert existencia_de(lote_paquetes, tunel) == Decimal("24")


# --- Pantalla ----------------------------------------------------------------------


def test_la_pantalla_ofrece_contar_los_paquetes(client, jefe_bodega, documento, lote_paquetes):
    client.force_login(jefe_bodega)
    contenido = client.get(
        reverse("recepcion:documento_detalle", args=[documento.pk])
    ).content.decode()
    assert reverse("recepcion:conteo_registrar", args=[lote_paquetes.pk]) in contenido
    assert reverse("recepcion:pesada_registrar", args=[lote_paquetes.pk]) not in contenido
    assert "24 paquetes" in contenido  # lo declarado, en su unidad
    assert 'data-unidad="PAQUETE"' in contenido  # la factura sabe la unidad de cada producto


def test_registrar_un_conteo_desde_la_pantalla(
    client, jefe_bodega, documento, lote_paquetes, tunel
):
    client.force_login(jefe_bodega)
    url = reverse("recepcion:conteo_registrar", args=[lote_paquetes.pk])
    respuesta = client.post(
        url,
        {"cantidad_paquetes": "24", "temperatura": "4", "ubicacion_destino": tunel.pk},
        follow=True,
    )
    assert Recepcion.objects.get().cantidad_paquetes == 24
    contenido = respuesta.content.decode()
    assert "Conteo registrado en el lote" in contenido
    assert "24 paquetes recibidos" in contenido


def test_la_pantalla_rechaza_paquetes_partidos_en_la_factura(
    client, jefe_bodega, documento, producto_paquete
):
    client.force_login(jefe_bodega)
    url = reverse("recepcion:linea_agregar", args=[documento.pk])
    respuesta = client.post(url, {"producto": producto_paquete.pk, "cantidad": "2.5"}, follow=True)
    assert any("unidades enteras" in str(m) for m in respuesta.context["messages"])
    assert not documento.lineas.exists()


def test_contar_exige_perfil_de_recepcion(client, consulta, lote_paquetes, tunel):
    client.force_login(consulta)
    url = reverse("recepcion:conteo_registrar", args=[lote_paquetes.pk])
    respuesta = client.post(
        url, {"cantidad_paquetes": "24", "temperatura": "4", "ubicacion_destino": tunel.pk}
    )
    assert respuesta.status_code == 403
    assert not Recepcion.objects.exists()
