"""El punto de venta en la unidad de cada producto: se vende por paquete entero o por kilo, y
los totales nunca mezclan unidades (RF-45 a RF-49, RF-04)."""

from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.puntoventa.consultas import totales_del_rango
from apps.puntoventa.models import VentaConsumidorFinal
from apps.puntoventa.servicios import registrar_movimiento_pdv, registrar_venta_consumidor


@pytest.fixture
def salsa_en_vitrina(punto_venta, producto_paquete, gerente):
    registrar_movimiento_pdv(
        ubicacion=punto_venta,
        producto=producto_paquete,
        tipo="ENTRADA_TRASLADO",
        cantidad="24",
        usuario=gerente,
    )
    return producto_paquete


def datos(punto, producto, cantidad, factura="FE-501"):
    return {
        "ubicacion": punto.pk,
        "numero_factura_siigo": factura,
        "form-TOTAL_FORMS": "1",
        "form-INITIAL_FORMS": "0",
        "form-0-producto": str(producto.pk),
        "form-0-cantidad": cantidad,
    }


def test_la_venta_no_parte_un_paquete(client, admin_pdv, punto_venta, salsa_en_vitrina):
    client.force_login(admin_pdv)
    url = reverse("puntoventa:venta_nueva", args=["consumidor"])
    respuesta = client.post(url, datos(punto_venta, salsa_en_vitrina, "1.5"))
    assert "unidades enteras" in respuesta.content.decode()
    assert not VentaConsumidorFinal.objects.exists()


def test_el_formulario_muestra_lo_disponible_en_paquetes(
    client, admin_pdv, punto_venta, salsa_en_vitrina
):
    client.force_login(admin_pdv)
    url = reverse("puntoventa:venta_nueva", args=["consumidor"])
    contenido = client.get(url, {"ubicacion": punto_venta.pk}).content.decode()
    assert "Crema marinera · 24 paquetes disponibles" in contenido


def test_venta_mixta_y_totales_por_unidad(
    client, admin_pdv, punto_venta, salsa_en_vitrina, con_stock
):
    venta = registrar_venta_consumidor(
        ubicacion=punto_venta,
        numero_factura_siigo="FE-502",
        lineas=[
            {"producto": salsa_en_vitrina, "cantidad": "3"},
            {"producto": con_stock, "cantidad": "2.5"},
        ],
        usuario=admin_pdv,
    )
    client.force_login(admin_pdv)
    detalle = client.get(
        reverse("puntoventa:venta_detalle", args=["consumidor", venta.pk])
    ).content.decode()
    assert "2,50 kg · 3 paquetes" in detalle
    lista = client.get(
        reverse("puntoventa:venta_lista"), {"ubicacion": punto_venta.pk}
    ).content.decode()
    assert "2,50 kg · 3 paquetes" in lista
    hoy = timezone.localdate()
    entradas, salidas = totales_del_rango(punto_venta, hoy, hoy)
    assert salidas == {"KG": Decimal("2.50"), "PAQUETE": Decimal("3")}
    assert entradas == {"KG": Decimal("30"), "PAQUETE": Decimal("24")}


def test_la_existencia_del_punto_va_en_su_unidad(client, admin_pdv, punto_venta, salsa_en_vitrina):
    client.force_login(admin_pdv)
    contenido = client.get(
        reverse("puntoventa:existencias"), {"ubicacion": punto_venta.pk}
    ).content.decode()
    assert "24 paquetes" in contenido


def test_la_administradora_solo_vende_en_su_punto(
    client, admin_pdv, punto_venta, salsa_en_vitrina, db
):
    """RN-07: aunque el formulario traiga otro punto, la venta queda en el suyo."""
    from apps.maestros.models import Ubicacion

    otro = Ubicacion.objects.create(codigo="PDV-09", nombre="Otro punto", tipo="PUNTO_VENTA")
    client.force_login(admin_pdv)
    url = reverse("puntoventa:venta_nueva", args=["consumidor"])
    client.post(url, datos(otro, salsa_en_vitrina, "1"))
    assert VentaConsumidorFinal.objects.get().ubicacion == punto_venta
