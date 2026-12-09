"""Inventario inicial en la unidad de cada producto: paquetes enteros que nunca nacen
embultados, kilos con decimales (RF-62, RN-01, RN-03)."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse

from apps.inventario.models import Lote
from apps.inventario.servicios import existencia_de
from apps.levantamiento.servicios import (
    LevantamientoInvalido,
    agregar_lote,
    agregar_producto,
    aprobar_levantamiento,
    crear_levantamiento,
)
from apps.puntoventa.servicios import existencia_pdv

VENCE = date.today() + timedelta(days=90)


@pytest.fixture
def de_bodega(bodega, jefe_bodega):
    return crear_levantamiento(ubicacion=bodega, usuario=jefe_bodega)


@pytest.fixture
def del_punto(punto_venta, admin_pdv):
    return crear_levantamiento(ubicacion=punto_venta, usuario=admin_pdv)


def contar(levantamiento, producto, usuario, cantidad, **extra):
    return agregar_lote(
        levantamiento=levantamiento,
        producto=producto,
        estado_producto="FRESCO",
        fecha_vencimiento=VENCE,
        cantidad=cantidad,
        usuario=usuario,
        **extra,
    )


def test_los_paquetes_se_cuentan_en_enteros(de_bodega, producto_paquete, jefe_bodega):
    detalle = contar(de_bodega, producto_paquete, jefe_bodega, "20")
    assert detalle.cantidad == Decimal("20")
    assert str(detalle).endswith("20 paquetes")


def test_un_paquete_no_se_parte(de_bodega, producto_paquete, jefe_bodega):
    with pytest.raises(LevantamientoInvalido, match="unidades enteras"):
        contar(de_bodega, producto_paquete, jefe_bodega, "2.5")
    assert not de_bodega.lotes.exists()


def test_los_kilos_admiten_decimales(de_bodega, producto, jefe_bodega):
    """Media libra se cuenta como 0,50 kg."""
    assert contar(de_bodega, producto, jefe_bodega, "0.5").cantidad == Decimal("0.50")


def test_lo_que_va_por_paquete_no_nace_embultado(de_bodega, producto_paquete, jefe_bodega):
    with pytest.raises(LevantamientoInvalido, match="no se embulta"):
        contar(
            de_bodega,
            producto_paquete,
            jefe_bodega,
            "20",
            estado_lote_resultante="EMBULTADO",
            cantidad_bultos=2,
        )


def test_al_aprobar_la_existencia_queda_en_su_unidad(
    de_bodega, del_punto, producto_paquete, bodega, punto_venta, jefe_bodega, admin_pdv, gerente
):
    contar(de_bodega, producto_paquete, jefe_bodega, "20")
    agregar_producto(
        levantamiento=del_punto, producto=producto_paquete, cantidad="8", usuario=admin_pdv
    )
    aprobar_levantamiento(levantamiento=de_bodega, usuario=gerente)
    aprobar_levantamiento(levantamiento=del_punto, usuario=gerente)
    lote = Lote.objects.get(producto=producto_paquete)
    assert existencia_de(lote, bodega) == Decimal("20")
    assert existencia_pdv(producto_paquete, punto_venta) == Decimal("8")


def test_el_pdv_tambien_cuenta_paquetes_enteros(del_punto, producto_paquete, admin_pdv):
    with pytest.raises(LevantamientoInvalido, match="unidades enteras"):
        agregar_producto(
            levantamiento=del_punto, producto=producto_paquete, cantidad="1.5", usuario=admin_pdv
        )


def test_contar_respeta_los_permisos(de_bodega, producto_paquete, admin_pdv, consulta):
    """RN-06: el administrador de PDV no cuenta la bodega; consulta no escribe."""
    for usuario in (admin_pdv, consulta):
        with pytest.raises(PermissionDenied):
            contar(de_bodega, producto_paquete, usuario, "20")


# --- Pantalla ----------------------------------------------------------------------


def fila(producto, **cambios):
    return {
        "producto": producto.pk,
        "estado_producto": "FRESCO",
        "fecha_vencimiento": VENCE.isoformat(),
        "cantidad": "20",
        "estado_lote_resultante": "DISPONIBLE",
        "cantidad_bultos": "",
        **cambios,
    }


def test_la_pantalla_cuenta_paquetes_y_los_muestra(
    client, jefe_bodega, de_bodega, producto_paquete
):
    client.force_login(jefe_bodega)
    url = reverse("levantamiento:linea_agregar", args=[de_bodega.pk])
    respuesta = client.post(url, fila(producto_paquete), follow=True)
    assert de_bodega.lotes.get().cantidad == Decimal("20")
    assert "20 paquetes" in respuesta.content.decode()


def test_la_pantalla_rechaza_paquetes_partidos(client, jefe_bodega, de_bodega, producto_paquete):
    client.force_login(jefe_bodega)
    url = reverse("levantamiento:linea_agregar", args=[de_bodega.pk])
    respuesta = client.post(url, fila(producto_paquete, cantidad="2.5"))
    assert "unidades enteras" in respuesta.context["form"].errors["cantidad"][0]
    assert not de_bodega.lotes.exists()


def test_la_pantalla_nunca_embulta_un_paquete(client, jefe_bodega, de_bodega, producto_paquete):
    """Si llega «embultado» para un paquete (sin JavaScript), queda disponible y sin bultos."""
    client.force_login(jefe_bodega)
    url = reverse("levantamiento:linea_agregar", args=[de_bodega.pk])
    client.post(
        url, fila(producto_paquete, estado_lote_resultante="EMBULTADO", cantidad_bultos="3")
    )
    detalle = de_bodega.lotes.get()
    assert (detalle.estado_lote_resultante, detalle.cantidad_bultos) == ("DISPONIBLE", None)


def test_la_lista_de_productos_trae_la_unidad(
    client, jefe_bodega, de_bodega, producto_paquete, producto
):
    client.force_login(jefe_bodega)
    url = reverse("levantamiento:levantamiento_detalle", args=[de_bodega.pk])
    contenido = client.get(url).content.decode()
    assert 'data-unidad="PAQUETE"' in contenido
    assert "SAL-001 · Crema marinera (paquetes)" in contenido
    assert "POL-001 · Pechuga (kg)" in contenido
    assert "data-conteo-unidad" in contenido


def test_cada_linea_contada_muestra_el_codigo_del_producto(
    client, jefe_bodega, de_bodega, producto_paquete, producto
):
    """Con nombres parecidos, el código dice exactamente qué producto tiene existencia."""
    client.force_login(jefe_bodega)
    url = reverse("levantamiento:linea_agregar", args=[de_bodega.pk])
    client.post(url, fila(producto_paquete))
    client.post(url, fila(producto, cantidad="12.5"))
    detalle = reverse("levantamiento:levantamiento_detalle", args=[de_bodega.pk])
    contenido = client.get(detalle).content.decode()
    assert "<th>Código</th>" in contenido
    assert '<td class="tabla__principal texto-codigo">SAL-001</td>' in contenido
    assert '<td class="tabla__principal texto-codigo">POL-001</td>' in contenido


def test_en_el_punto_de_venta_tambien_se_ve_el_codigo(
    client, admin_pdv, del_punto, producto_paquete
):
    client.force_login(admin_pdv)
    url = reverse("levantamiento:linea_agregar", args=[del_punto.pk])
    client.post(url, {"producto": producto_paquete.pk, "cantidad": "24"})
    detalle = reverse("levantamiento:levantamiento_detalle", args=[del_punto.pk])
    contenido = client.get(detalle).content.decode()
    assert '<td class="tabla__principal texto-codigo">SAL-001</td>' in contenido
    assert "24 paquetes" in contenido
