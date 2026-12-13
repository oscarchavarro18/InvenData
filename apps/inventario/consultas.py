"""Consultas de lectura sobre el inventario para el tablero y los listados.

Aquí no se modifica nada: el inventario solo cambia a través de `registrar_movimiento`.
"""

from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Case, Exists, OuterRef, Sum, Value, When
from django.utils import timezone

from apps.auditoria.models import AccionAuditoria, Auditoria
from apps.inventario.models import EstadoProducto, Existencia, Lote, Movimiento
from apps.maestros import unidades

# Un lote con existencia que vence dentro de este número de días se considera «por vencer».
# Es provisional: pasará a ser un parámetro de la tabla `parametro` cuando se defina con Pid.
DIAS_POR_VENCER = 7
CERO = Decimal("0")


def lotes_con_existencia():
    """Lotes que todavía tienen producto en alguna ubicación, con su total (`cantidad`) en la
    unidad del producto."""
    return (
        Lote.objects.filter(existencias__cantidad__gt=0)
        .select_related("producto")
        .annotate(cantidad=Sum("existencias__cantidad"))
    )


def lotes_por_vencer(dias=DIAS_POR_VENCER):
    """Lotes con existencia que vencen en `dias` días o menos (incluye los ya vencidos).

    Cada lote trae `dias_restantes`; negativo significa que ya venció.
    """
    hoy = timezone.localdate()
    limite = hoy + timedelta(days=dias)
    lotes = list(lotes_con_existencia().filter(fecha_vencimiento__lte=limite))
    lotes.sort(key=lambda lote: (lote.fecha_vencimiento, lote.codigo))
    for lote in lotes:
        lote.dias_restantes = (lote.fecha_vencimiento - hoy).days
    return lotes


def existencia_en_bodega():
    """Existencia positiva de toda la bodega sumada por unidad: {unidad: total}.

    Nunca suma kilos con paquetes: cada unidad lleva su propio total.
    """
    pares = (
        Existencia.objects.filter(cantidad__gt=0)
        .values_list("lote__producto__unidad_medida")
        .annotate(total=Sum("cantidad"))
        .order_by()
    )
    return unidades.totales(pares)


def historial_de_lote(lote):
    """Movimientos del lote en orden cronológico, desde su ingreso hasta su destino final (RF-22).

    Cada movimiento trae `sentido` (ENTRADA, SALIDA o TRASLADO, RN-18) según las ubicaciones
    que lleva, y `reversado`, que indica si ya tiene un reverso (RN-17). Los reversos son
    movimientos más del historial y apuntan al original con `movimiento_reversado`.
    """
    reversos = Movimiento.objects.filter(movimiento_reversado=OuterRef("pk"))
    return (
        lote.movimientos.select_related("usuario", "ubicacion_origen", "ubicacion_destino")
        .annotate(
            sentido=Case(
                When(
                    ubicacion_origen__isnull=False,
                    ubicacion_destino__isnull=False,
                    then=Value("TRASLADO"),
                ),
                When(ubicacion_origen__isnull=True, then=Value("ENTRADA")),
                default=Value("SALIDA"),
            ),
            reversado=Exists(reversos),
        )
        .order_by("fecha_hora", "id")
    )


def existencia_del_lote(lote):
    """Dónde está hoy el lote: sus existencias positivas por ubicación."""
    return (
        lote.existencias.filter(cantidad__gt=0)
        .select_related("ubicacion")
        .order_by("ubicacion__codigo")
    )


def orden_de_origen(lote):
    """Orden de transformación que creó el lote, o None si no viene de una (RF-28)."""
    registro = lote.registros_transformacion.select_related("orden").first()
    return None if registro is None else registro.orden


def _legible(campo, valor):
    if valor in (None, ""):
        return "—"
    if campo == "fecha_vencimiento":
        return date.fromisoformat(valor).strftime("%d/%m/%Y")
    if campo == "estado_producto":
        return EstadoProducto(valor).label
    return str(valor)


def correcciones_de_lote(lote):
    """Las correcciones de datos que hizo el Gerente sobre el lote, de la más reciente a la
    más antigua, leídas de la auditoría (RF-10). Cada una trae sus cambios ya legibles."""
    from apps.inventario.servicios import CAMPOS_CORREGIBLES

    registros = (
        Auditoria.objects.filter(
            entidad=Lote._meta.db_table,
            registro_id=lote.pk,
            accion=AccionAuditoria.MODIFICAR,
            valor_nuevo__has_key="motivo_correccion",
        )
        .select_related("usuario")
        .order_by("-fecha_hora", "-id")
    )
    correcciones = []
    for registro in registros:
        antes, despues = registro.valor_anterior or {}, registro.valor_nuevo
        cambios = [
            {
                "campo": nombre,
                "antes": _legible(campo, antes.get(campo)),
                "despues": _legible(campo, despues.get(campo)),
            }
            for campo, nombre in CAMPOS_CORREGIBLES.items()
            if antes.get(campo) != despues.get(campo)
        ]
        correcciones.append(
            {
                "fecha": registro.fecha_hora,
                "usuario": registro.usuario.nombre_completo,
                "cambios": cambios,
                "texto": "; ".join(f"{c['campo']}: {c['antes']} → {c['despues']}" for c in cambios),
                "motivo": despues["motivo_correccion"],
                "bultos": despues.get("bultos_corregidos") or 0,
            }
        )
    return correcciones
