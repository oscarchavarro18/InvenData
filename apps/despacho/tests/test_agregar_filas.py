"""Tablas de formulario que crecen: las filas fijas no limitan cuántos productos se registran.

Cada pantalla trae el botón «Agregar» y el molde de fila vacía (empty_form) que usa el
JavaScript; el servidor acepta tantas filas como envíe el navegador, hasta el tope del formset.
Cubre el traslado a PDV (RF-38), la venta (RF-46), el conteo (RF-54) y los derivados (RF-24).
"""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.despacho.models import TrasladoPdv
from apps.inventario.models import Lote
from apps.inventario.servicios import registrar_movimiento
from apps.puntoventa.servicios import registrar_movimiento_pdv


def _tiene_boton_y_molde(contenido, maximo):
    assert 'data-agregar-fila="form"' in contenido
    assert f'data-max="{maximo}"' in contenido
    assert 'data-filas="form"' in contenido
    assert '<template data-molde="form">' in contenido
    assert "form-__prefix__-" in contenido


@pytest.fixture
def siete_lotes(datos_lote, zona_bultos, gerente):
    lotes = []
    for numero in range(1, 8):
        lote = Lote.objects.create(
            codigo=f"LI-{numero:06d}", origen="INVENTARIO_INICIAL", **datos_lote
        )
        registrar_movimiento(
            lote=lote,
            tipo="INVENTARIO_INICIAL",
            cantidad="10",
            usuario=gerente,
            ubicacion_destino=zona_bultos,
        )
        lotes.append(lote)
    return lotes


def test_el_traslado_trae_el_boton_para_agregar_lotes(client, jefe_bodega, en_bultos, zona_bultos):
    client.force_login(jefe_bodega)
    url = reverse("despacho:traslado_crear") + f"?ubicacion_origen={zona_bultos.pk}"
    contenido = client.get(url).content.decode()
    _tiene_boton_y_molde(contenido, 50)
    assert "L-000001" in contenido.split('<template data-molde="form">')[1]  # el molde ofrece lotes


def test_un_traslado_de_mas_de_cinco_lotes_se_guarda_completo(
    client, jefe_bodega, siete_lotes, zona_bultos, punto_venta
):
    client.force_login(jefe_bodega)
    datos = {
        "ubicacion_origen": zona_bultos.pk,
        "ubicacion_destino": punto_venta.pk,
        "nombre_entrega": "Domiciliario",
        "form-TOTAL_FORMS": "7",
        "form-INITIAL_FORMS": "0",
        "form-MIN_NUM_FORMS": "0",
        "form-MAX_NUM_FORMS": "50",
    }
    for indice, lote in enumerate(siete_lotes):
        datos[f"form-{indice}-candidato"] = str(lote.pk)
        datos[f"form-{indice}-cantidad"] = "2"

    client.post(reverse("despacho:traslado_crear"), datos)

    traslado = TrasladoPdv.objects.get()
    assert traslado.detalles.count() == 7
    assert {d.lote for d in traslado.detalles.all()} == set(siete_lotes)
    assert sum(d.cantidad for d in traslado.detalles.all()) == Decimal("14")


def test_un_error_en_una_fila_agregada_no_guarda_nada(
    client, jefe_bodega, siete_lotes, zona_bultos, punto_venta
):
    client.force_login(jefe_bodega)
    datos = {
        "ubicacion_origen": zona_bultos.pk,
        "ubicacion_destino": punto_venta.pk,
        "nombre_entrega": "Domiciliario",
        "form-TOTAL_FORMS": "6",
        "form-INITIAL_FORMS": "0",
        "form-MIN_NUM_FORMS": "0",
        "form-MAX_NUM_FORMS": "50",
        "form-0-candidato": str(siete_lotes[0].pk),
        "form-0-cantidad": "2",
        "form-5-candidato": str(siete_lotes[5].pk),  # sexta fila, sin cantidad
    }

    respuesta = client.post(reverse("despacho:traslado_crear"), datos)

    assert not TrasladoPdv.objects.exists()
    contenido = respuesta.content.decode()
    assert "Indique cuánto se envía de este lote." in contenido
    assert 'name="form-TOTAL_FORMS" value="6"' in contenido  # conserva las filas agregadas


def test_el_pdv_no_crea_traslados_aunque_agregue_filas(client, admin_pdv):
    client.force_login(admin_pdv)
    assert client.get(reverse("despacho:traslado_crear")).status_code == 403


def test_la_venta_trae_el_boton_para_agregar_productos(
    client, admin_pdv, punto_venta, producto, gerente
):
    registrar_movimiento_pdv(
        ubicacion=punto_venta,
        producto=producto,
        tipo="INVENTARIO_INICIAL",
        cantidad="30",
        usuario=gerente,
    )
    client.force_login(admin_pdv)
    contenido = client.get(reverse("puntoventa:venta_nueva", args=["consumidor"])).content.decode()
    _tiene_boton_y_molde(contenido, 30)


def test_el_conteo_trae_el_boton_para_agregar_productos(client, jefe_bodega, bodega):
    client.force_login(jefe_bodega)
    contenido = client.get(reverse("conteo:conteo_nuevo")).content.decode()
    _tiene_boton_y_molde(contenido, 100)
