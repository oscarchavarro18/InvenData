"""El inventario de bodega en la unidad de cada producto: paquetes enteros, kilos con
decimales, y totales que nunca mezclan unidades (RF-04, RF-18, RF-19, RF-22)."""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.core.consultas import cadena_del_dia
from apps.inventario.consultas import existencia_en_bodega
from apps.inventario.servicios import (
    ExistenciaInsuficiente,
    MovimientoInvalido,
    existencia_de,
    registrar_movimiento,
)
from apps.puntoventa.servicios import MovimientoPdvInvalido, registrar_movimiento_pdv


def entra(lote, cantidad, usuario, ubicacion):
    return registrar_movimiento(
        lote=lote,
        tipo="INVENTARIO_INICIAL",
        cantidad=cantidad,
        usuario=usuario,
        ubicacion_destino=ubicacion,
    )


@pytest.fixture
def paquetes(producto_paquete, lote_de, gerente, bodega):
    lote = lote_de(producto_paquete)
    entra(lote, "20", gerente, bodega)
    return lote


@pytest.fixture
def kilos(producto, lote_de, gerente, bodega):
    lote = lote_de(producto, "L-KG-01")
    entra(lote, "8.25", gerente, bodega)
    return lote


# --- Servicio único de movimientos -------------------------------------------------


def test_los_paquetes_se_mueven_en_enteros(paquetes, bodega, tunel, gerente):
    registrar_movimiento(
        lote=paquetes,
        tipo="TRASLADO_INTERNO",
        cantidad="5",
        usuario=gerente,
        ubicacion_origen=bodega,
        ubicacion_destino=tunel,
    )
    assert existencia_de(paquetes, bodega) == Decimal("15")
    assert existencia_de(paquetes, tunel) == Decimal("5")


def test_ningun_movimiento_parte_un_paquete(paquetes, bodega, tunel, gerente):
    with pytest.raises(MovimientoInvalido, match="unidades enteras"):
        registrar_movimiento(
            lote=paquetes,
            tipo="TRASLADO_INTERNO",
            cantidad="2.5",
            usuario=gerente,
            ubicacion_origen=bodega,
            ubicacion_destino=tunel,
        )
    assert existencia_de(paquetes, bodega) == Decimal("20")


def test_los_kilos_admiten_decimales(kilos, bodega):
    assert existencia_de(kilos, bodega) == Decimal("8.25")


def test_el_faltante_se_explica_en_la_unidad_del_producto(paquetes, bodega, tunel, gerente):
    with pytest.raises(ExistenciaInsuficiente, match="disponible 20 paquetes, solicitado 21"):
        registrar_movimiento(
            lote=paquetes,
            tipo="TRASLADO_INTERNO",
            cantidad="21",
            usuario=gerente,
            ubicacion_origen=bodega,
            ubicacion_destino=tunel,
        )


def test_el_punto_de_venta_tampoco_parte_paquetes(producto_paquete, punto_venta, gerente):
    with pytest.raises(MovimientoPdvInvalido, match="unidades enteras"):
        registrar_movimiento_pdv(
            ubicacion=punto_venta,
            producto=producto_paquete,
            tipo="INVENTARIO_INICIAL",
            cantidad="1.5",
            usuario=gerente,
        )


# --- Totales ----------------------------------------------------------------------


def test_la_existencia_de_bodega_se_suma_por_unidad(paquetes, kilos, lote, bodega, gerente):
    entra(lote, "12.5", gerente, bodega)
    assert existencia_en_bodega() == {"KG": Decimal("20.75"), "PAQUETE": Decimal("20")}


def test_la_cadena_del_dia_separa_las_unidades(paquetes, kilos):
    almacen = next(e for e in cadena_del_dia() if e["id"] == "almacen")
    assert almacen["totales"] == {"KG": Decimal("8.25"), "PAQUETE": Decimal("20")}


# --- Pantallas --------------------------------------------------------------------


def test_el_inventario_muestra_cada_lote_en_su_unidad(client, jefe_bodega, paquetes, kilos):
    client.force_login(jefe_bodega)
    contenido = client.get(reverse("inventario:existencias")).content.decode()
    assert "20 paquetes" in contenido
    assert "8,25 kg" in contenido
    # Lo que va por paquete no se embulta: no se ofrece.
    embultar = reverse(
        "embultaje:registro_crear", args=[paquetes.pk, paquetes.existencias.get().ubicacion_id]
    )
    assert embultar not in contenido


def test_el_historial_del_lote_va_en_su_unidad(client, jefe_bodega, paquetes):
    client.force_login(jefe_bodega)
    contenido = client.get(reverse("inventario:lote_detalle", args=[paquetes.pk])).content.decode()
    assert contenido.count("20 paquetes") >= 2  # existencia total y el movimiento de entrada


def test_el_tablero_muestra_los_totales_por_unidad(client, jefe_bodega, paquetes, kilos):
    client.force_login(jefe_bodega)
    contenido = client.get(reverse("inicio")).content.decode()
    assert "cifra--extra" in contenido
    assert "<small>paquetes</small>" in contenido
    assert "<small>kg</small>" in contenido


def test_el_traslado_de_paquetes_pide_enteros(client, jefe_bodega, paquetes, bodega, tunel):
    client.force_login(jefe_bodega)
    url = reverse("inventario:trasladar", args=[paquetes.pk, bodega.pk])
    pantalla = client.get(url)
    assert pantalla.context["form"].fields["cantidad"].label == "Cantidad (paquetes)"
    respuesta = client.post(url, {"destino": tunel.pk, "cantidad": "2.5"})
    assert "unidades enteras" in respuesta.context["form"].errors["cantidad"][0]
    respuesta = client.post(url, {"destino": tunel.pk, "cantidad": "5"}, follow=True)
    assert "Se trasladaron 5 paquetes del lote" in respuesta.content.decode()


def test_el_traslado_lo_hace_solo_quien_opera_la_bodega(client, consulta, paquetes, bodega):
    client.force_login(consulta)
    url = reverse("inventario:trasladar", args=[paquetes.pk, bodega.pk])
    assert client.get(url).status_code == 403
