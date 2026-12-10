"""Embultaje con cambio de producto: lo fresco que se embulta queda congelado (RF-30, RN-23,
RN-26, RF-28, RF-10).

Lo embultado sale del lote de origen (CONSUMO_EMBULTAJE) y entra a un lote del producto
resultante (PRODUCCION_EMBULTAJE), ligado al de origen. El residuo sigue siendo la merma del
lote de origen al cerrarlo.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from apps.auditoria.models import Auditoria
from apps.embultaje.models import EmbultajeRegistro
from apps.embultaje.servicios import EmbultajeInvalido, cerrar_lote, validar_lote_embultable
from apps.inventario.models import Lote, Movimiento
from apps.inventario.servicios import ErrorInventario, existencia_de
from apps.maestros.models import Producto
from apps.reportes.consultas.clasificacion import ENTRADA, SALIDA, clase_bodega
from apps.reportes.consultas.trazabilidad import trazabilidad
from apps.transformacion.servicios import TransformacionInvalida, crear_orden


@pytest.fixture
def congelado(producto):
    return Producto.objects.create(
        codigo="POL-002",
        nombre="Pechuga congelada",
        unidad_medida="KG",
        categoria=producto.categoria,
    )


def _fila(reporte, titulo, dato):
    seccion = next(s for s in reporte.secciones if s.titulo == titulo)
    return next(f["valor"] for f in seccion.filas if f["dato"] == dato)


# --- Camino principal ----------------------------------------------------------


def test_lo_embultado_pasa_a_un_lote_congelado_ligado_al_fresco(
    embultar, en_bodega, bodega, zona_bultos, congelado
):
    registro = embultar(total_kilos="60", producto_resultante=congelado)

    nuevo = registro.lote_resultante
    assert nuevo.producto == congelado
    assert nuevo.origen == "EMBULTAJE"
    assert nuevo.lote_origen == en_bodega
    assert nuevo.estado_producto == "CONGELADO"
    assert nuevo.fecha_vencimiento == en_bodega.fecha_vencimiento
    assert nuevo.estado == "EMBULTADO"
    assert nuevo.total_embultado_kg == Decimal("60")
    assert nuevo.codigo == f"L-{nuevo.pk:06d}"
    # El fresco baja en origen y no llega a la zona de bultos; llega el congelado.
    assert existencia_de(en_bodega, bodega) == Decimal("40")
    assert existencia_de(en_bodega, zona_bultos) == Decimal("0")
    assert existencia_de(nuevo, zona_bultos) == Decimal("60")
    consumo = Movimiento.objects.get(lote=en_bodega, tipo="CONSUMO_EMBULTAJE")
    assert (consumo.ubicacion_origen, consumo.cantidad) == (bodega, Decimal("60"))
    produccion = Movimiento.objects.get(lote=nuevo, tipo="PRODUCCION_EMBULTAJE")
    assert (produccion.ubicacion_destino, produccion.cantidad) == (zona_bultos, Decimal("60"))
    assert "L-000001" in produccion.observacion


def test_las_tandas_del_mismo_lote_se_suman_al_mismo_congelado(embultar, zona_bultos, congelado):
    primero = embultar(total_kilos="30", producto_resultante=congelado).lote_resultante
    segundo = embultar(total_kilos="20", producto_resultante=congelado).lote_resultante

    assert primero == segundo
    primero.refresh_from_db()
    assert primero.total_embultado_kg == Decimal("50")
    assert existencia_de(primero, zona_bultos) == Decimal("50")


def test_otro_vencimiento_es_otro_lote(embultar, congelado):
    vence = timezone.localdate() + timedelta(days=180)
    primero = embultar(total_kilos="30", producto_resultante=congelado).lote_resultante
    segundo = embultar(
        total_kilos="20", producto_resultante=congelado, vencimiento_resultante=vence
    ).lote_resultante

    assert primero != segundo
    assert segundo.fecha_vencimiento == vence


def test_los_bultos_llevan_el_vencimiento_del_congelado(embultar, congelado):
    vence = timezone.localdate() + timedelta(days=180)
    registro = embultar(
        usa_calculo_bultos=True,
        cantidad_bultos=2,
        peso_por_bulto="25",
        producto_resultante=congelado,
        vencimiento_resultante=vence,
    )
    assert [b.fecha_vencimiento for b in registro.bultos.all()] == [vence, vence]


def test_al_convertir_puede_guardarse_en_la_misma_ubicacion_y_la_merma_cuadra(
    embultar, en_bodega, bodega, congelado, jefe_bodega
):
    registro = embultar(ubicacion_destino=bodega, total_kilos="90", producto_resultante=congelado)
    nuevo = registro.lote_resultante
    assert existencia_de(en_bodega, bodega) == Decimal("10")
    assert existencia_de(nuevo, bodega) == Decimal("90")

    cerrado = cerrar_lote(lote=en_bodega, usuario=jefe_bodega)

    assert cerrado.merma_vs_origen_kg == Decimal("10")
    assert cerrado.total_embultado_kg == Decimal("90")
    assert existencia_de(en_bodega, bodega) == Decimal("0")
    assert existencia_de(nuevo, bodega) == Decimal("90")  # lo congelado no es merma


def test_queda_en_auditoria(embultar, congelado, jefe_bodega):
    registro = embultar(total_kilos="30", producto_resultante=congelado)
    nuevo = registro.lote_resultante
    assert Auditoria.objects.filter(
        entidad="lote", registro_id=nuevo.pk, accion="CREAR", usuario=jefe_bodega
    ).exists()
    embultar(total_kilos="10", producto_resultante=congelado)
    assert Auditoria.objects.filter(
        entidad="lote", registro_id=nuevo.pk, accion="MODIFICAR"
    ).exists()


def test_el_congelado_no_se_vuelve_a_embultar_ni_el_fresco_se_transforma(
    embultar, en_bodega, bodega, congelado, jefe_bodega
):
    nuevo = embultar(total_kilos="30", producto_resultante=congelado).lote_resultante
    with pytest.raises(EmbultajeInvalido):
        validar_lote_embultable(nuevo)
    en_bodega.producto.admite_transformacion = True
    en_bodega.producto.save(update_fields=["admite_transformacion"])
    with pytest.raises(TransformacionInvalida, match="embultaje"):
        crear_orden(
            lote=en_bodega, ubicacion_origen=bodega, cantidad_consumida="5", usuario=jefe_bodega
        )


def test_la_trazabilidad_une_el_fresco_y_el_congelado(embultar, en_bodega, congelado):
    nuevo = embultar(total_kilos="30", producto_resultante=congelado).lote_resultante

    del_congelado = trazabilidad(nuevo)
    assert _fila(del_congelado, "Identificación y origen", "Embultado desde el lote").startswith(
        "L-000001"
    )
    del_fresco = trazabilidad(en_bodega)
    embultajes = next(s for s in del_fresco.secciones if s.titulo == "Embultaje")
    assert nuevo.codigo in embultajes.filas[0]["resultado"]
    derivados = next(s for s in del_fresco.secciones if s.titulo == "Lotes derivados")
    assert [f["lote"] for f in derivados.filas] == [nuevo.codigo]


def test_los_reportes_cuentan_la_salida_y_la_entrada():
    assert clase_bodega("CONSUMO_EMBULTAJE") == SALIDA
    assert clase_bodega("PRODUCCION_EMBULTAJE") == ENTRADA


# --- Errores de negocio ----------------------------------------------------------


def test_sin_cambio_de_producto_no_se_guarda_en_la_misma_ubicacion(embultar, bodega):
    with pytest.raises(EmbultajeInvalido, match="Sin cambio de producto"):
        embultar(ubicacion_destino=bodega, total_kilos="5")


@pytest.mark.parametrize("caso", ["mismo", "paquete", "inactivo", "vencido"])
def test_el_producto_resultante_debe_ser_valido(
    request, embultar, en_bodega, congelado, producto_paquete, caso
):
    datos = {"total_kilos": "5", "producto_resultante": congelado}
    if caso == "mismo":
        datos["producto_resultante"] = en_bodega.producto
    elif caso == "paquete":
        datos["producto_resultante"] = producto_paquete
    elif caso == "inactivo":
        congelado.activo = False
        congelado.save(update_fields=["activo"])
    else:
        datos["vencimiento_resultante"] = timezone.localdate() - timedelta(days=1)
    lotes = Lote.objects.count()

    with pytest.raises(EmbultajeInvalido):
        embultar(**datos)

    assert Lote.objects.count() == lotes
    assert not EmbultajeRegistro.objects.exists()


def test_no_se_convierte_mas_de_lo_que_hay(embultar, en_bodega, bodega, congelado):
    with pytest.raises(ErrorInventario):
        embultar(total_kilos="150", producto_resultante=congelado)
    assert existencia_de(en_bodega, bodega) == Decimal("100")
    assert not Lote.objects.filter(producto=congelado).exists()


@pytest.mark.parametrize("perfil", ["consulta", "admin_pdv"])
def test_solo_bodega_convierte(request, embultar, congelado, perfil):
    with pytest.raises(PermissionDenied):
        embultar(
            usuario=request.getfixturevalue(perfil),
            total_kilos="5",
            producto_resultante=congelado,
        )


# --- Pantalla ----------------------------------------------------------------------


@pytest.fixture
def cliente(client, jefe_bodega):
    client.force_login(jefe_bodega)
    return client


def test_la_pantalla_ofrece_el_producto_resultante_y_la_misma_ubicacion(
    cliente, en_bodega, bodega, congelado
):
    url = reverse("embultaje:registro_crear", args=[en_bodega.pk, bodega.pk])
    form = cliente.get(url).context["form"]
    assert congelado in form.fields["producto_resultante"].queryset
    assert en_bodega.producto not in form.fields["producto_resultante"].queryset
    assert bodega in form.fields["ubicacion_destino"].queryset
    assert form.fields["vencimiento_resultante"].initial == en_bodega.fecha_vencimiento


def test_registrar_la_conversion_desde_la_pantalla(cliente, en_bodega, bodega, congelado):
    url = reverse("embultaje:registro_crear", args=[en_bodega.pk, bodega.pk])
    respuesta = cliente.post(
        url,
        {
            "producto_resultante": congelado.pk,
            "estado_producto_resultante": "CONGELADO",
            "vencimiento_resultante": en_bodega.fecha_vencimiento.isoformat(),
            "ubicacion_destino": bodega.pk,
            "total_kilos": "95",
        },
        follow=True,
    )

    nuevo = Lote.objects.get(producto=congelado)
    contenido = respuesta.content.decode()
    assert f"como Pechuga congelada (lote {nuevo.codigo})" in contenido
    assert existencia_de(nuevo, bodega) == Decimal("95")
    detalle = reverse("embultaje:registro_detalle", args=[EmbultajeRegistro.objects.get().pk])
    assert "Se convirtió en" in cliente.get(detalle).content.decode()


def test_sin_producto_resultante_la_misma_ubicacion_muestra_el_error(cliente, en_bodega, bodega):
    url = reverse("embultaje:registro_crear", args=[en_bodega.pk, bodega.pk])
    respuesta = cliente.post(url, {"ubicacion_destino": bodega.pk, "total_kilos": "5"})
    assert "Sin cambio de producto" in respuesta.content.decode()
    assert not EmbultajeRegistro.objects.exists()
