"""Servicio de movimientos de inventario (RF-18 a RF-22).

Es el único camino para mover inventario: cada llamada registra un movimiento en el historial
y actualiza la existencia del lote, todo dentro de una sola transacción. Si cualquier regla
falla no queda nada a medias. Nadie debe escribir en Movimiento o Existencia por otra vía.

Las cantidades están en la unidad del producto del lote (kilos o paquetes); por eso aquí
se exige además que los paquetes sean enteros (`apps.maestros.unidades`).
"""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db import transaction

from apps.auditoria.models import AccionAuditoria
from apps.auditoria.servicios import instantanea, registrar
from apps.inventario.models import (
    EstadoLote,
    Existencia,
    Lote,
    MotivoAjuste,
    Movimiento,
    TipoMovimiento,
)
from apps.maestros import unidades
from apps.maestros.models import TipoUbicacion

# Qué ubicaciones lleva cada tipo de movimiento (DBML, nota de movimiento.tipo).
SOLO_DESTINO = {
    TipoMovimiento.RECEPCION,
    TipoMovimiento.INVENTARIO_INICIAL,
    TipoMovimiento.PRODUCCION_TRANSFORMACION,
    TipoMovimiento.PRODUCCION_EMBULTAJE,
}
SOLO_ORIGEN = {
    TipoMovimiento.CONSUMO_TRANSFORMACION,
    TipoMovimiento.CONSUMO_EMBULTAJE,
    TipoMovimiento.DESPACHO_MAYORISTA,
    TipoMovimiento.MERMA_EMBULTAJE,
}
ORIGEN_Y_DESTINO = {
    TipoMovimiento.TRASLADO_INTERNO,
    TipoMovimiento.EMBULTAJE,
    TipoMovimiento.TRASLADO_PDV,
}
# Los motivos que por definición restan o suman (RF-53).
MOTIVOS_QUE_RESTAN = {MotivoAjuste.PERDIDA, MotivoAjuste.VENCIMIENTO}
MOTIVOS_QUE_SUMAN = {MotivoAjuste.SOBRANTE}

CERO = Decimal("0")
DOS_DECIMALES = Decimal("0.01")
LIMITE = Decimal("100000000")  # decimal(10,2): 8 enteros como máximo


class ErrorInventario(Exception):
    """Base de los errores por reglas de negocio del inventario."""


class MovimientoInvalido(ErrorInventario):
    """El movimiento pedido rompe una regla (ubicaciones, cantidad, motivo...)."""


class ExistenciaInsuficiente(ErrorInventario):
    """Se pidió sacar más de lo que hay: la existencia nunca queda negativa."""


def existencia_de(lote, ubicacion):
    """Cantidad actual del lote en la ubicación; cero si nunca ha tenido existencia ahí."""
    cantidad = (
        Existencia.objects.filter(lote=lote, ubicacion=ubicacion)
        .values_list("cantidad", flat=True)
        .first()
    )
    return CERO if cantidad is None else cantidad


def _validar_cantidad(cantidad):
    try:
        valor = Decimal(str(cantidad))
    except InvalidOperation:
        raise MovimientoInvalido("La cantidad no es un número válido.") from None
    if not valor.is_finite():
        raise MovimientoInvalido("La cantidad no es un número válido.")
    if valor <= CERO:
        raise MovimientoInvalido("La cantidad debe ser mayor que cero.")
    if valor != valor.quantize(DOS_DECIMALES):
        raise MovimientoInvalido("La cantidad admite como máximo dos decimales.")
    if valor >= LIMITE:
        raise MovimientoInvalido("La cantidad es demasiado grande.")
    return valor


def _validar_ubicaciones(tipo, origen, destino):
    if tipo == TipoMovimiento.AJUSTE_CONTEO:
        if (origen is None) == (destino is None):
            raise MovimientoInvalido(
                "Un ajuste de conteo lleva una sola ubicación: destino si suma, origen si resta."
            )
    else:
        pide_origen = tipo in SOLO_ORIGEN or tipo in ORIGEN_Y_DESTINO
        pide_destino = tipo in SOLO_DESTINO or tipo in ORIGEN_Y_DESTINO
        if pide_origen != (origen is not None) or pide_destino != (destino is not None):
            raise MovimientoInvalido(
                f"El tipo {tipo} no lleva esa combinación de ubicación de origen y de destino."
            )
        if tipo in ORIGEN_Y_DESTINO and origen.pk == destino.pk:
            raise MovimientoInvalido("El origen y el destino no pueden ser la misma ubicación.")

    # La existencia por lote solo se lleva en bodega; el punto de venta tiene la suya.
    for ubicacion in (origen, destino):
        if ubicacion is None:
            continue
        es_punto_venta = ubicacion.tipo == TipoUbicacion.PUNTO_VENTA
        if tipo == TipoMovimiento.TRASLADO_PDV and ubicacion is destino:
            if not es_punto_venta:
                raise MovimientoInvalido("El destino de un traslado a punto de venta debe serlo.")
        elif es_punto_venta:
            raise MovimientoInvalido(
                f"{ubicacion.nombre} es un punto de venta: allí no se lleva existencia por lote."
            )


def _validar_ajuste(usuario, motivo, observacion, origen):
    if not usuario.es_gerente:
        raise PermissionDenied("Solo el Gerente puede registrar ajustes de conteo.")
    if motivo not in MotivoAjuste.values:
        raise MovimientoInvalido("El ajuste de conteo exige un motivo de la lista.")
    if observacion is None:
        raise MovimientoInvalido("El ajuste de conteo exige una observación escrita.")
    resta = origen is not None
    if motivo in MOTIVOS_QUE_RESTAN and not resta:
        raise MovimientoInvalido(f"Un ajuste por {motivo} resta: lleva ubicación de origen.")
    if motivo in MOTIVOS_QUE_SUMAN and resta:
        raise MovimientoInvalido(f"Un ajuste por {motivo} suma: lleva ubicación de destino.")


def _aplicar(lote, ubicacion, delta):
    """Suma o resta `delta` a la existencia del lote en la ubicación, bloqueando la fila."""
    bloqueadas = Existencia.objects.select_for_update()
    if delta < CERO:
        try:
            existencia = bloqueadas.get(lote=lote, ubicacion=ubicacion)
        except Existencia.DoesNotExist:
            existencia = None
        disponible = CERO if existencia is None else existencia.cantidad
        if disponible + delta < CERO:
            producto = lote.producto
            raise ExistenciaInsuficiente(
                f"No hay existencia suficiente del lote {lote.codigo} en {ubicacion.nombre}: "
                f"disponible {unidades.formatear(disponible, producto)}, solicitado "
                f"{unidades.formatear(-delta, producto)}."
            )
    else:
        existencia, _ = bloqueadas.get_or_create(
            lote=lote, ubicacion=ubicacion, defaults={"cantidad": CERO}
        )
    existencia.cantidad += delta
    existencia.save(update_fields=["cantidad", "actualizado_en"])


def _crear_movimiento(lote, tipo, cantidad, usuario, origen, destino, extra):
    """Aplica el efecto sobre la existencia y deja el movimiento en el historial."""
    if origen is not None:
        _aplicar(lote, origen, -cantidad)
    # Un traslado a punto de venta solo descuenta en bodega: el destino queda como dato.
    if destino is not None and tipo != TipoMovimiento.TRASLADO_PDV:
        _aplicar(lote, destino, cantidad)
    return Movimiento.objects.create(
        lote=lote,
        tipo=tipo,
        cantidad=cantidad,
        usuario=usuario,
        ubicacion_origen=origen,
        ubicacion_destino=destino,
        **extra,
    )


@transaction.atomic
def registrar_movimiento(
    *,
    lote,
    tipo,
    cantidad,
    usuario,
    ubicacion_origen=None,
    ubicacion_destino=None,
    motivo_ajuste=None,
    observacion=None,
    fecha_hora=None,
):
    """Registra un movimiento y actualiza la existencia. Devuelve el Movimiento creado."""
    if tipo not in TipoMovimiento.values:
        raise MovimientoInvalido(f"El tipo de movimiento {tipo!r} no existe.")
    cantidad = _validar_cantidad(cantidad)
    observacion = (observacion or "").strip() or None
    _validar_ubicaciones(tipo, ubicacion_origen, ubicacion_destino)
    if tipo == TipoMovimiento.AJUSTE_CONTEO:
        _validar_ajuste(usuario, motivo_ajuste, observacion, ubicacion_origen)
    elif motivo_ajuste is not None:
        raise MovimientoInvalido("El motivo de ajuste solo aplica a los ajustes de conteo.")

    # Se bloquea el lote y se relee: así el estado es el real y dos personas no se pisan.
    lote = Lote.objects.select_for_update().get(pk=lote.pk)
    error = unidades.problema(cantidad, lote.producto)
    if error:
        raise MovimientoInvalido(error)
    embulta = (TipoMovimiento.EMBULTAJE, TipoMovimiento.CONSUMO_EMBULTAJE)
    if tipo in embulta and lote.estado == EstadoLote.EMBULTADO:
        raise MovimientoInvalido(f"El lote {lote.codigo} ya está embultado.")

    extra = {"motivo_ajuste": motivo_ajuste, "observacion": observacion}
    if fecha_hora is not None:  # si no se indica, el modelo pone la hora actual
        extra["fecha_hora"] = fecha_hora
    return _crear_movimiento(
        lote, tipo, cantidad, usuario, ubicacion_origen, ubicacion_destino, extra
    )


def _registro_de_embultaje(movimiento):
    """El registro de embultaje que generó el movimiento, si lo hay (sin importar el módulo)."""
    for relacion in ("registro_embultaje", "registro_embultaje_produccion"):
        try:
            return getattr(movimiento, relacion)
        except ObjectDoesNotExist:
            continue
    return None


def _compensar(original, lote, usuario, observacion):
    """Los ajustes inversos de un movimiento: primero lo que resta, luego lo que suma."""
    extra = {
        "motivo_ajuste": MotivoAjuste.ERROR_CONTEO,
        "observacion": observacion,
        "movimiento_reversado": original,
    }
    ajustes = []
    # Primero lo que resta: si el saldo ya no alcanza, falla antes de sumar nada.
    if original.ubicacion_destino_id and original.tipo != TipoMovimiento.TRASLADO_PDV:
        ajustes.append(
            _crear_movimiento(
                lote,
                TipoMovimiento.AJUSTE_CONTEO,
                original.cantidad,
                usuario,
                original.ubicacion_destino,
                None,
                extra,
            )
        )
    if original.ubicacion_origen_id:
        ajustes.append(
            _crear_movimiento(
                lote,
                TipoMovimiento.AJUSTE_CONTEO,
                original.cantidad,
                usuario,
                None,
                original.ubicacion_origen,
                extra,
            )
        )
    return ajustes


def _reversar_embultaje(registro, usuario, observacion, ip):
    """Deshace una tanda embultada completa (RF-09, RN-26).

    Con cambio de producto son dos movimientos: lo que entró al lote resultante sale de nuevo
    y lo consumido vuelve al lote de origen, y el total embultado del resultante se descuenta.
    Con el lote de origen ya cerrado no se reversa: su merma quedó calculada con esa tanda.
    """
    # Mismo orden que el embultaje: primero el lote de origen y después el resultante.
    lote = Lote.objects.select_for_update().get(pk=registro.lote_id)
    resultante = None
    if registro.lote_resultante_id:
        resultante = Lote.objects.select_for_update().get(pk=registro.lote_resultante_id)
    if lote.estado == EstadoLote.EMBULTADO:
        raise MovimientoInvalido(
            f"El lote {lote.codigo} ya se cerró como embultado y su merma quedó calculada con "
            "este embultaje: ya no se puede reversar. Corrija la diferencia con un ajuste."
        )
    ajustes = []
    for original, de_lote in (
        (registro.movimiento_produccion, resultante),
        (registro.movimiento, lote),
    ):
        if original is None or Movimiento.objects.filter(movimiento_reversado=original).exists():
            continue
        ajustes += _compensar(original, de_lote, usuario, observacion)
    if resultante is not None and registro.movimiento_produccion_id:
        anterior = instantanea(resultante)
        resultante.total_embultado_kg = (resultante.total_embultado_kg or 0) - registro.total_kilos
        resultante.save(update_fields=["total_embultado_kg"])
        registrar(
            usuario=usuario,
            entidad=Lote._meta.db_table,
            registro_id=resultante.pk,
            accion=AccionAuditoria.MODIFICAR,
            valor_anterior=anterior,
            valor_nuevo=instantanea(resultante),
            ip=ip,
        )
    return ajustes


@transaction.atomic
def reversar_movimiento(*, movimiento, usuario, observacion, ip=None):
    """Deshace un movimiento con ajustes inversos, sin editar nada (RF-09).

    Cada efecto del original se compensa con un AJUSTE_CONTEO por ERROR_CONTEO que apunta a él:
    un traslado de dos lados genera dos ajustes. Si el movimiento es de un embultaje, se deshace
    la tanda completa, también lo que entró al lote del producto resultante. Devuelve la lista
    de ajustes creados.
    """
    if not usuario.es_gerente:
        raise PermissionDenied("Solo el Gerente puede reversar movimientos.")
    observacion = (observacion or "").strip() or None
    if observacion is None:
        raise MovimientoInvalido("El reverso exige una observación escrita.")

    original = Movimiento.objects.get(pk=movimiento.pk)
    if original.movimiento_reversado_id is not None:
        raise MovimientoInvalido("Un reverso no se puede reversar.")
    registro = _registro_de_embultaje(original)
    if registro is not None:
        ajustes = _reversar_embultaje(registro, usuario, observacion, ip)
        if not ajustes:
            raise MovimientoInvalido("El movimiento ya fue reversado.")
        return ajustes

    # Mismo orden que registrar_movimiento: primero el lote, así dos reversos no se cruzan.
    lote = Lote.objects.select_for_update().get(pk=original.lote_id)
    if Movimiento.objects.filter(movimiento_reversado=original).exists():
        raise MovimientoInvalido("El movimiento ya fue reversado.")
    return _compensar(original, lote, usuario, observacion)


@transaction.atomic
def trasladar_entre_zonas(*, lote, origen, destino, cantidad, usuario, observacion=None, ip=None):
    """Mueve producto de un lote entre dos zonas de la bodega (RF-19, RN-18).

    Solo el Gerente y el Jefe de bodega. El destino debe estar activo; el origen puede estar
    inactivo, para poder vaciar una zona que se dejó de usar. No cambia el estado del producto:
    estar en el túnel no significa que ya esté congelado. La observación es opcional. El
    movimiento y su rastro en auditoría (RF-10) quedan en la misma transacción.
    """
    if not usuario.puede_operar_bodega:
        raise PermissionDenied("Solo el Gerente y el Jefe de bodega trasladan inventario.")
    if not destino.activo:
        raise MovimientoInvalido(f"{destino.nombre} está inactiva: no puede recibir producto.")
    movimiento = registrar_movimiento(
        lote=lote,
        tipo=TipoMovimiento.TRASLADO_INTERNO,
        cantidad=cantidad,
        usuario=usuario,
        ubicacion_origen=origen,
        ubicacion_destino=destino,
        observacion=observacion,
    )
    movimiento.refresh_from_db()  # lo que quedó guardado (fecha, decimales con dos cifras)
    registrar(
        usuario=usuario,
        entidad=Movimiento._meta.db_table,
        registro_id=movimiento.pk,
        accion=AccionAuditoria.CREAR,
        valor_nuevo=instantanea(movimiento),
        ip=ip,
    )
    return movimiento
