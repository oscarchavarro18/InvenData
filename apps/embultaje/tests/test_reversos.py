"""Embultajes reversados: lo que se reversa no cuenta como embultado (RF-09, RF-30, RN-26).

Cada registro queda ligado al movimiento que generó. Si el Gerente lo reversa, la tanda deja
de sumar al total embultado y a la merma del cierre; con cambio de producto se deshace la tanda
completa. Con el lote ya cerrado no se reversa, porque su merma quedó calculada.
"""

import importlib
from decimal import Decimal

import pytest
from django.apps import apps as registro_de_apps
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from apps.auditoria.models import Auditoria
from apps.conteo.servicios import reversar_bodega
from apps.embultaje.consultas import resumen_de_cierre
from apps.embultaje.models import EmbultajeRegistro
from apps.embultaje.servicios import cerrar_lote
from apps.inventario.models import Movimiento
from apps.inventario.servicios import (
    ErrorInventario,
    MovimientoInvalido,
    existencia_de,
    registrar_movimiento,
)
from apps.maestros.models import Producto
from apps.reportes.consultas.mermas import mermas_por_etapa
from apps.reportes.consultas.trazabilidad import trazabilidad


@pytest.fixture
def congelado(producto):
    return Producto.objects.create(
        codigo="POL-002",
        nombre="Pechuga congelada",
        unidad_medida="KG",
        categoria=producto.categoria,
    )


def _reversar(movimiento, gerente):
    return reversar_bodega(movimiento=movimiento, usuario=gerente, observacion="Se registró mal")


# --- Enlace con los movimientos ------------------------------------------------


def test_el_registro_queda_ligado_a_sus_movimientos(embultar, congelado):
    simple = embultar(total_kilos="20")
    convertido = embultar(total_kilos="30", producto_resultante=congelado)

    assert simple.movimiento.tipo == "EMBULTAJE"
    assert simple.movimiento_produccion is None
    assert convertido.movimiento.tipo == "CONSUMO_EMBULTAJE"
    assert convertido.movimiento_produccion.tipo == "PRODUCCION_EMBULTAJE"
    assert convertido.movimiento_produccion.lote == convertido.lote_resultante


def test_la_migracion_liga_los_registros_que_ya_existian(embultar, congelado):
    simple = embultar(total_kilos="20")
    convertido = embultar(total_kilos="30", producto_resultante=congelado)
    esperado = {
        simple.pk: (simple.movimiento_id, None),
        convertido.pk: (convertido.movimiento_id, convertido.movimiento_produccion_id),
    }
    EmbultajeRegistro.objects.update(movimiento=None, movimiento_produccion=None)

    migracion = importlib.import_module(
        "apps.embultaje.migrations.0004_embultajeregistro_movimientos"
    )
    migracion.ligar_movimientos(registro_de_apps, None)

    for registro in EmbultajeRegistro.objects.all():
        assert (registro.movimiento_id, registro.movimiento_produccion_id) == esperado[registro.pk]


# --- Lo reversado no cuenta ------------------------------------------------------


def test_un_embultaje_reversado_no_suma_al_cierre(embultar, en_bodega, bodega, gerente, congelado):
    """El caso de L-000040: una tanda reversada, otra convertida; el total es solo la vigente."""
    errado = embultar(total_kilos="30")
    _reversar(errado.movimiento, gerente)
    embultar(total_kilos="60", producto_resultante=congelado)

    resumen = resumen_de_cierre(en_bodega)
    assert resumen.registros == 1
    assert resumen.total_embultado == Decimal("60")
    lote = cerrar_lote(lote=en_bodega, usuario=gerente)
    assert lote.total_embultado_kg == Decimal("60")
    assert lote.merma_vs_origen_kg == Decimal("40")
    assert existencia_de(en_bodega, bodega) == Decimal("0")


def test_un_lote_con_todo_reversado_no_se_cierra(embultar, en_bodega, gerente):
    errado = embultar(total_kilos="30")
    _reversar(errado.movimiento, gerente)

    assert resumen_de_cierre(en_bodega).registros == 0
    with pytest.raises(Exception, match="no tiene embultajes registrados"):
        cerrar_lote(lote=en_bodega, usuario=gerente)


# --- Reversar un cambio de producto -----------------------------------------------


@pytest.mark.parametrize("cual", ["movimiento", "movimiento_produccion"])
def test_reversar_una_conversion_deshace_la_tanda_completa(
    embultar, en_bodega, bodega, zona_bultos, gerente, congelado, cual
):
    registro = embultar(total_kilos="60", producto_resultante=congelado)
    congelado_lote = registro.lote_resultante

    ajustes = _reversar(getattr(registro, cual), gerente)

    assert len(ajustes) == 2
    assert existencia_de(en_bodega, bodega) == Decimal("100")
    assert existencia_de(congelado_lote, zona_bultos) == Decimal("0")
    congelado_lote.refresh_from_db()
    assert congelado_lote.total_embultado_kg == Decimal("0")
    assert not EmbultajeRegistro.objects.vigentes().exists()
    assert Movimiento.objects.filter(movimiento_reversado=registro.movimiento).exists()
    assert Movimiento.objects.filter(movimiento_reversado=registro.movimiento_produccion).exists()
    assert Auditoria.objects.filter(
        entidad="lote", registro_id=congelado_lote.pk, accion="MODIFICAR"
    ).exists()


def test_una_conversion_ya_reversada_no_se_reversa_otra_vez(embultar, gerente, congelado):
    registro = embultar(total_kilos="60", producto_resultante=congelado)
    _reversar(registro.movimiento, gerente)

    with pytest.raises(MovimientoInvalido, match="ya fue reversado"):
        _reversar(registro.movimiento_produccion, gerente)


def test_si_el_congelado_ya_salio_no_se_reversa_nada(
    embultar, en_bodega, bodega, zona_bultos, gerente, congelado
):
    registro = embultar(total_kilos="60", producto_resultante=congelado)
    congelado_lote = registro.lote_resultante
    registrar_movimiento(
        lote=congelado_lote,
        tipo="TRASLADO_INTERNO",
        cantidad="60",
        usuario=gerente,
        ubicacion_origen=zona_bultos,
        ubicacion_destino=bodega,
    )

    with pytest.raises(ErrorInventario):
        _reversar(registro.movimiento, gerente)
    assert existencia_de(en_bodega, bodega) == Decimal("40")
    assert not Movimiento.objects.filter(movimiento_reversado__isnull=False).exists()


def test_con_el_lote_cerrado_el_embultaje_ya_no_se_reversa(
    embultar, en_bodega, bodega, gerente, congelado
):
    registro = embultar(total_kilos="60", producto_resultante=congelado)
    cerrar_lote(lote=en_bodega, usuario=gerente)

    with pytest.raises(MovimientoInvalido, match="ya se cerró como embultado"):
        _reversar(registro.movimiento_produccion, gerente)
    assert not Movimiento.objects.filter(movimiento_reversado__isnull=False).exists()


def test_solo_el_gerente_reversa_un_embultaje(embultar, jefe_bodega, congelado):
    registro = embultar(total_kilos="60", producto_resultante=congelado)

    with pytest.raises(PermissionDenied):
        reversar_bodega(movimiento=registro.movimiento, usuario=jefe_bodega, observacion="x")


# --- Pantallas y reportes ---------------------------------------------------------


def test_las_pantallas_marcan_lo_reversado_y_no_lo_suman(
    client, embultar, en_bodega, gerente, congelado
):
    errado = embultar(total_kilos="30")
    _reversar(errado.movimiento, gerente)
    embultar(total_kilos="60", producto_resultante=congelado)
    client.force_login(gerente)

    documento = client.get(
        reverse("embultaje:documento_detalle", args=[errado.documento_embultaje_id])
    ).content.decode()
    assert "Reversado" in documento
    assert "60,00 kg" in documento or "60.00 kg" in documento
    assert "90,00" not in documento and "90.00" not in documento
    detalle = client.get(reverse("embultaje:registro_detalle", args=[errado.pk])).content.decode()
    assert "reversó este embultaje" in detalle
    cierre = client.get(reverse("embultaje:lote_cerrar", args=[en_bodega.pk])).content.decode()
    assert "90,00" not in cierre and "90.00" not in cierre


def test_la_pantalla_de_reverso_avisa_que_deshace_la_tanda(client, embultar, gerente, congelado):
    registro = embultar(total_kilos="60", producto_resultante=congelado)
    client.force_login(gerente)

    url = reverse("conteo:reverso_bodega", args=[registro.movimiento_id])
    assert "se reversa la tanda completa" in client.get(url).content.decode()


def test_la_trazabilidad_marca_la_tanda_reversada(embultar, en_bodega, gerente):
    errado = embultar(total_kilos="30")
    _reversar(errado.movimiento, gerente)

    reporte = trazabilidad(en_bodega)
    seccion = next(s for s in reporte.secciones if s.titulo.startswith("Embultaje"))
    assert "reversado" in seccion.filas[0]["resultado"]


def test_mermas_por_etapa_no_cuenta_dos_veces_lo_convertido(
    embultar, en_bodega, gerente, congelado
):
    """El lote congelado nace cerrado: su total ya está en el lote fresco que se cerró."""
    embultar(total_kilos="60", producto_resultante=congelado)
    cerrar_lote(lote=en_bodega, usuario=gerente)

    hoy = timezone.localdate()
    filas, _ = mermas_por_etapa(hoy, hoy, None)
    embultaje = next(f for f in filas if f["etapa"] == "Embultaje")
    assert embultaje["base"] == Decimal("100")
    assert embultaje["merma"] == Decimal("40")
    assert embultaje["eventos"] == 1
