"""Quitar una pesada o un conteo registrado por error mientras el documento sigue abierto.

Las tandas no tocan la existencia hasta el cierre (RF-15, RF-17), así que quitar una antes
de cerrar no descuadra nada. Queda constancia en la auditoría (RF-10).
"""

from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.auditoria.models import Auditoria
from apps.inventario.models import Movimiento
from apps.recepcion.models import DocumentoProveedorLinea, EstadoDocumento, Recepcion
from apps.recepcion.servicios import (
    RecepcionInvalida,
    cantidad_recibida,
    crear_lote_recepcion,
    quitar_tanda,
    registrar_conteo_paquetes,
    registrar_pesada,
)

VENCE = date(2027, 6, 4)


@pytest.fixture
def lote_abierto(linea):
    return crear_lote_recepcion(linea=linea, estado_producto="FRESCO", fecha_vencimiento=VENCE)


def _pesar(lote, canastilla, tunel, usuario, bruto="178.50"):
    return registrar_pesada(
        lote=lote,
        tipo_embalaje=canastilla,
        cantidad_embalajes=10,
        peso_bruto=bruto,
        temperatura="9",
        ubicacion_destino=tunel,
        usuario=usuario,
    )


def _url(tanda):
    return reverse("recepcion:tanda_quitar", args=[tanda.pk])


# --- Camino principal -------------------------------------------------------------


def test_quitar_una_pesada_repetida_corrige_lo_recibido(
    client, jefe_bodega, lote_abierto, canastilla, tunel
):
    buena = _pesar(lote_abierto, canastilla, tunel, jefe_bodega, "173.30")
    repetida = _pesar(lote_abierto, canastilla, tunel, jefe_bodega)
    linea = lote_abierto.documento_proveedor_linea
    assert cantidad_recibida(linea) == Decimal("301.80")  # 148,30 + 153,50 netos (tara 25 kg)

    client.force_login(jefe_bodega)
    respuesta = client.post(_url(repetida), follow=True)

    assert list(Recepcion.objects.all()) == [buena]
    assert cantidad_recibida(linea) == Decimal("148.30")
    assert respuesta.redirect_chain[-1][0].endswith(f"#lote-{lote_abierto.pk}")
    assert "Pesada quitada del lote" in [str(m) for m in respuesta.context["messages"]][0]
    assert not Movimiento.objects.exists()  # nada tocó la existencia


def test_queda_en_la_auditoria_con_todos_sus_datos(
    client, jefe_bodega, lote_abierto, canastilla, tunel
):
    tanda = _pesar(lote_abierto, canastilla, tunel, jefe_bodega)
    tanda_id = tanda.pk
    client.force_login(jefe_bodega)
    client.post(_url(tanda))

    rastro = Auditoria.objects.get(entidad="recepcion", registro_id=tanda_id, accion="ANULAR")
    assert rastro.usuario == jefe_bodega
    assert rastro.valor_nuevo is None
    assert rastro.valor_anterior["peso_bruto"] == "178.50"
    assert rastro.valor_anterior["cantidad_embalajes"] == 10


def test_quitar_un_conteo_de_paquetes(client, jefe_bodega, linea, producto_paquete, tunel):
    linea_paq = DocumentoProveedorLinea.objects.create(
        documento_proveedor=linea.documento_proveedor,
        producto=producto_paquete,
        cantidad=Decimal("24"),
    )
    lote = crear_lote_recepcion(linea=linea_paq, estado_producto="FRESCO", fecha_vencimiento=VENCE)
    conteo = registrar_conteo_paquetes(
        lote=lote,
        cantidad_paquetes=24,
        temperatura="4",
        ubicacion_destino=tunel,
        usuario=jefe_bodega,
    )
    client.force_login(jefe_bodega)
    respuesta = client.post(_url(conteo), follow=True)
    assert not Recepcion.objects.exists()
    mensajes = [str(m) for m in respuesta.context["messages"]]
    assert mensajes == [f"Conteo quitado del lote {lote.codigo}."]


def test_el_boton_aparece_en_cada_tanda_del_documento_abierto(
    client, jefe_bodega, lote_abierto, canastilla, tunel
):
    tanda = _pesar(lote_abierto, canastilla, tunel, jefe_bodega)
    client.force_login(jefe_bodega)
    url = reverse(
        "recepcion:documento_detalle",
        args=[lote_abierto.documento_proveedor_linea.documento_proveedor_id],
    )
    contenido = client.get(url).content.decode()
    assert _url(tanda) in contenido
    assert "¿Quitar la pesada de 178,50 kg brutos (10 × Canastilla)" in contenido


# --- Errores de negocio -------------------------------------------------------------


def test_con_el_documento_cerrado_ya_no_se_quita(jefe_bodega, lote_abierto, canastilla, tunel):
    tanda = _pesar(lote_abierto, canastilla, tunel, jefe_bodega)
    documento = lote_abierto.documento_proveedor_linea.documento_proveedor
    type(documento).objects.filter(pk=documento.pk).update(estado=EstadoDocumento.CERRADO)
    with pytest.raises(RecepcionInvalida, match="ya está cerrado"):
        quitar_tanda(tanda=tanda)
    assert Recepcion.objects.filter(pk=tanda.pk).exists()


def test_cerrado_la_pantalla_avisa_y_no_muestra_el_boton(
    client, jefe_bodega, lote_abierto, canastilla, tunel
):
    tanda = _pesar(lote_abierto, canastilla, tunel, jefe_bodega)
    documento = lote_abierto.documento_proveedor_linea.documento_proveedor
    type(documento).objects.filter(pk=documento.pk).update(estado=EstadoDocumento.CERRADO)
    client.force_login(jefe_bodega)

    respuesta = client.post(_url(tanda), follow=True)
    assert Recepcion.objects.filter(pk=tanda.pk).exists()
    assert any("ya está cerrado" in str(m) for m in respuesta.context["messages"])
    detalle = client.get(reverse("recepcion:documento_detalle", args=[documento.pk]))
    assert _url(tanda) not in detalle.content.decode()


def test_solo_por_post(client, jefe_bodega, lote_abierto, canastilla, tunel):
    tanda = _pesar(lote_abierto, canastilla, tunel, jefe_bodega)
    client.force_login(jefe_bodega)
    assert client.get(_url(tanda)).status_code == 405
    assert Recepcion.objects.filter(pk=tanda.pk).exists()


# --- Permisos -----------------------------------------------------------------------


@pytest.mark.parametrize("perfil", ["consulta", "admin_pdv"])
def test_quien_no_opera_la_recepcion_no_quita(
    request, client, perfil, jefe_bodega, lote_abierto, canastilla, tunel
):
    tanda = _pesar(lote_abierto, canastilla, tunel, jefe_bodega)
    client.force_login(request.getfixturevalue(perfil))
    assert client.post(_url(tanda)).status_code == 403
    assert Recepcion.objects.filter(pk=tanda.pk).exists()


def test_el_gerente_tambien_puede_quitar(
    client, gerente, jefe_bodega, lote_abierto, canastilla, tunel
):
    tanda = _pesar(lote_abierto, canastilla, tunel, jefe_bodega)
    client.force_login(gerente)
    client.post(_url(tanda))
    assert not Recepcion.objects.exists()
