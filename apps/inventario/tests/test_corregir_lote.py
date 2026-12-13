"""El Gerente corrige el vencimiento o el estado de un lote mal digitado (RF-09, RF-10).

La corrección no toca existencias ni movimientos; deja el dato anterior, el nuevo y el motivo
en la auditoría, se ve en el historial y en la trazabilidad, y arrastra a los bultos que
heredaron el vencimiento del lote.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from apps.auditoria.models import Auditoria
from apps.embultaje.models import Bulto
from apps.embultaje.servicios import registrar_embultaje
from apps.inventario.consultas import correcciones_de_lote, lotes_por_vencer
from apps.inventario.models import Lote, Movimiento
from apps.inventario.servicios import (
    CorreccionInvalida,
    corregir_lote,
    existencia_de,
    registrar_movimiento,
)
from apps.maestros.models import Ubicacion
from apps.reportes.consultas.trazabilidad import trazabilidad

MOTIVO = "Se digitó mal en la recepción; la etiqueta dice otra fecha."


@pytest.fixture
def en_bodega(lote, bodega, gerente):
    registrar_movimiento(
        lote=lote, tipo="RECEPCION", cantidad="100", usuario=gerente, ubicacion_destino=bodega
    )
    lote.refresh_from_db()
    return lote


def _corregir(lote, usuario, **cambios):
    datos = {
        "fecha_vencimiento": lote.fecha_vencimiento,
        "estado_producto": lote.estado_producto,
        "motivo": MOTIVO,
        **cambios,
    }
    return corregir_lote(lote=lote, usuario=usuario, **datos)


# --- Camino principal -------------------------------------------------------------


def test_corregir_el_vencimiento_no_toca_la_existencia(en_bodega, bodega, gerente):
    nueva = timezone.localdate() + timedelta(days=90)
    movimientos = Movimiento.objects.count()

    cambios = _corregir(en_bodega, gerente, fecha_vencimiento=nueva)

    en_bodega.refresh_from_db()
    assert en_bodega.fecha_vencimiento == nueva
    assert [c[0] for c in cambios] == ["fecha_vencimiento"]
    assert existencia_de(en_bodega, bodega) == Decimal("100")
    assert Movimiento.objects.count() == movimientos


def test_un_lote_vencido_por_error_deja_de_aparecer_como_vencido(en_bodega, gerente):
    Lote.objects.filter(pk=en_bodega.pk).update(fecha_vencimiento=date(2026, 10, 2))
    en_bodega.refresh_from_db()
    assert en_bodega in lotes_por_vencer()

    _corregir(en_bodega, gerente, fecha_vencimiento=timezone.localdate() + timedelta(days=60))

    assert en_bodega not in lotes_por_vencer()


def test_corregir_el_estado_del_producto(en_bodega, gerente):
    _corregir(en_bodega, gerente, estado_producto="CONGELADO")

    en_bodega.refresh_from_db()
    assert en_bodega.estado_producto == "CONGELADO"


def test_la_auditoria_guarda_antes_despues_y_motivo(en_bodega, gerente):
    anterior = en_bodega.fecha_vencimiento
    nueva = anterior + timedelta(days=30)

    _corregir(en_bodega, gerente, fecha_vencimiento=nueva)

    registro = Auditoria.objects.get(entidad="lote", registro_id=en_bodega.pk, accion="MODIFICAR")
    assert registro.usuario == gerente
    assert registro.valor_anterior["fecha_vencimiento"] == anterior.isoformat()
    assert registro.valor_nuevo["fecha_vencimiento"] == nueva.isoformat()
    assert registro.valor_nuevo["motivo_correccion"] == MOTIVO
    [correccion] = correcciones_de_lote(en_bodega)
    assert correccion["motivo"] == MOTIVO
    assert correccion["cambios"] == [
        {
            "campo": "Vencimiento",
            "antes": anterior.strftime("%d/%m/%Y"),
            "despues": nueva.strftime("%d/%m/%Y"),
        }
    ]


def test_los_bultos_toman_el_nuevo_vencimiento(en_bodega, bodega, gerente):
    bultos = Ubicacion.objects.create(codigo="BUL-01", nombre="Zona de bultos", tipo="ZONA_BULTOS")
    registrar_embultaje(
        lote=en_bodega,
        ubicacion_origen=bodega,
        ubicacion_destino=bultos,
        usuario=gerente,
        usa_calculo_bultos=True,
        cantidad_bultos=3,
        peso_por_bulto="25",
    )
    nueva = en_bodega.fecha_vencimiento + timedelta(days=10)

    _corregir(en_bodega, gerente, fecha_vencimiento=nueva)

    assert set(Bulto.objects.values_list("fecha_vencimiento", flat=True)) == {nueva}
    assert correcciones_de_lote(en_bodega)[0]["bultos"] == 3


def test_la_trazabilidad_muestra_la_correccion(en_bodega, gerente):
    _corregir(en_bodega, gerente, estado_producto="CONGELADO")

    reporte = trazabilidad(en_bodega)
    seccion = next(s for s in reporte.secciones if s.titulo == "Correcciones de datos")
    assert "Estado del producto: Fresco → Congelado" in seccion.filas[0]["texto"]


# --- Errores de negocio -----------------------------------------------------------


def test_no_vence_antes_de_la_fecha_del_documento(en_bodega, gerente):
    with pytest.raises(CorreccionInvalida, match="01/10/2026"):
        _corregir(en_bodega, gerente, fecha_vencimiento=date(2026, 9, 30))
    assert not Auditoria.objects.filter(entidad="lote", accion="MODIFICAR").exists()


def test_el_inventario_inicial_admite_un_vencimiento_pasado(datos_lote, gerente):
    lote = Lote.objects.create(codigo="LI-000001", origen="INVENTARIO_INICIAL", **datos_lote)

    _corregir(lote, gerente, fecha_vencimiento=date(2020, 1, 1))

    lote.refresh_from_db()
    assert lote.fecha_vencimiento == date(2020, 1, 1)


def test_sin_motivo_no_se_corrige(en_bodega, gerente):
    with pytest.raises(CorreccionInvalida, match="motivo"):
        _corregir(en_bodega, gerente, estado_producto="CONGELADO", motivo="   ")


def test_sin_cambios_no_hay_nada_que_corregir(en_bodega, gerente):
    with pytest.raises(CorreccionInvalida, match="No cambió"):
        _corregir(en_bodega, gerente)


@pytest.mark.parametrize("perfil", ["jefe_bodega", "consulta"])
def test_solo_el_gerente_corrige(en_bodega, perfil, request):
    usuario = request.getfixturevalue(perfil)
    with pytest.raises(PermissionDenied):
        _corregir(en_bodega, usuario, estado_producto="CONGELADO")


# --- Pantallas --------------------------------------------------------------------


def test_la_pantalla_corrige_y_el_historial_lo_muestra(client, en_bodega, gerente):
    client.force_login(gerente)
    url = reverse("inventario:lote_corregir", args=[en_bodega.pk])
    nueva = en_bodega.fecha_vencimiento + timedelta(days=20)

    respuesta = client.post(
        url,
        {
            "fecha_vencimiento": nueva.isoformat(),
            "estado_producto": "FRESCO",
            "motivo": MOTIVO,
        },
        follow=True,
    )

    contenido = respuesta.content.decode()
    assert "Se corrigió el lote L-000001" in contenido
    assert "Correcciones de datos" in contenido
    assert MOTIVO in contenido
    assert "Corregido" in contenido


def test_la_pantalla_muestra_el_error_de_negocio(client, en_bodega, gerente):
    client.force_login(gerente)
    url = reverse("inventario:lote_corregir", args=[en_bodega.pk])

    respuesta = client.post(
        url,
        {"fecha_vencimiento": "2026-09-01", "estado_producto": "FRESCO", "motivo": MOTIVO},
    )

    assert respuesta.status_code == 200
    assert "no puede vencer antes del 01/10/2026" in respuesta.content.decode()


def test_solo_el_gerente_ve_el_boton_y_la_pantalla(client, en_bodega, gerente, jefe_bodega):
    detalle = reverse("inventario:lote_detalle", args=[en_bodega.pk])
    corregir = reverse("inventario:lote_corregir", args=[en_bodega.pk])
    client.force_login(jefe_bodega)
    assert corregir not in client.get(detalle).content.decode()
    assert client.get(corregir).status_code == 403
    client.force_login(gerente)
    assert corregir in client.get(detalle).content.decode()
    assert client.get(corregir).status_code == 200
