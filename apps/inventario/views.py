"""Pantallas del inventario de bodega (M3).

Consultar es de todo perfil menos el administrador de punto de venta, que nunca ve la bodega
(RN-06); trasladar entre zonas exige perfil de gerente o jefe de bodega (RF-02, RF-19).
"""

from decimal import Decimal

from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.auditoria.servicios import ip_de
from apps.core.paginacion import paginar
from apps.core.permisos import acceso_bodega, operador_de_bodega, solo_gerente
from apps.inventario.consultas import (
    DIAS_POR_VENCER,
    correcciones_de_lote,
    existencia_del_lote,
    existencia_en_bodega,
    historial_de_lote,
    lotes_con_existencia,
    lotes_por_vencer,
    orden_de_origen,
)
from apps.inventario.forms import CorreccionLoteForm, TrasladoForm
from apps.inventario.models import EstadoLote, Existencia, Lote
from apps.inventario.servicios import (
    CAMPOS_CORREGIBLES,
    ErrorInventario,
    corregir_lote,
    trasladar_entre_zonas,
    vencimiento_minimo,
)
from apps.maestros import unidades
from apps.maestros.models import Ubicacion


@acceso_bodega
def existencias(request):
    """Existencia actual por lote y ubicación, con búsqueda por producto, lote o ubicación."""
    filas = Existencia.objects.filter(cantidad__gt=0).select_related("lote__producto", "ubicacion")
    q = request.GET.get("q", "").strip()
    ubicacion = request.GET.get("ubicacion", "").strip()
    if q:
        filas = filas.filter(
            Q(lote__codigo__icontains=q)
            | Q(lote__producto__nombre__icontains=q)
            | Q(lote__producto__codigo__icontains=q)
        )
    if ubicacion.isdigit():
        filas = filas.filter(ubicacion_id=int(ubicacion))
    filas = filas.order_by("lote__fecha_vencimiento", "lote__codigo", "ubicacion__codigo")

    pagina, consulta = paginar(request, filas)
    contexto = {
        "pagina": pagina,
        "consulta": consulta,
        "q": q,
        "ubicacion": ubicacion,
        "ubicaciones": Ubicacion.objects.filter(activo=True),
        "hoy": timezone.localdate(),
        "existencia_en_bodega": existencia_en_bodega(),
        "lotes_con_existencia": lotes_con_existencia().count(),
        "n_por_vencer": len(lotes_por_vencer()),
        "dias_por_vencer": DIAS_POR_VENCER,
    }
    return render(request, "inventario/existencias.html", contexto)


@acceso_bodega
def lote_detalle(request, pk):
    """Historial de un lote: de dónde viene, dónde está y todo lo que le ha pasado (RF-22)."""
    lote = get_object_or_404(
        Lote.objects.select_related(
            "producto",
            "lote_origen",
            "cerrado_por",
            "documento_proveedor_linea__documento_proveedor",
        ),
        pk=pk,
    )
    existencias_lote = list(existencia_del_lote(lote))
    pagina, consulta = paginar(request, historial_de_lote(lote))
    contexto = {
        "lote": lote,
        "existencias": existencias_lote,
        "total": sum((e.cantidad for e in existencias_lote), Decimal("0")),
        "derivados": lote.derivados.select_related("producto"),
        "orden_origen": orden_de_origen(lote),
        # Cerrar el embultaje (M5) se ofrece si el lote sigue abierto y ya se embultó algo.
        "puede_cerrar_embultaje": request.user.puede_operar_bodega
        and lote.estado == EstadoLote.DISPONIBLE
        and lote.registros_embultaje.exists(),
        "correcciones": correcciones_de_lote(lote),
        "pagina": pagina,
        "consulta": consulta,
        "hoy": timezone.localdate(),
    }
    return render(request, "inventario/lote_detalle.html", contexto)


@solo_gerente
def lote_corregir(request, pk):
    """El Gerente corrige el vencimiento o el estado de un lote mal digitado (RF-09, RF-10)."""
    lote = get_object_or_404(
        Lote.objects.select_related("producto", "documento_proveedor_linea__documento_proveedor"),
        pk=pk,
    )
    form = CorreccionLoteForm(
        request.POST if request.method == "POST" else None,
        initial={
            "fecha_vencimiento": lote.fecha_vencimiento,
            "estado_producto": lote.estado_producto,
        },
    )
    if request.method == "POST" and form.is_valid():
        try:
            cambios = corregir_lote(
                lote=lote, usuario=request.user, ip=ip_de(request), **form.cleaned_data
            )
        except ErrorInventario as error:
            form.add_error(None, str(error))
        else:
            detalle = "; ".join(
                f"{CAMPOS_CORREGIBLES[campo].lower()}: {_legible(antes)} → {_legible(despues)}"
                for campo, antes, despues in cambios
            )
            messages.success(request, f"Se corrigió el lote {lote.codigo} ({detalle}).")
            return redirect("inventario:lote_detalle", pk=lote.pk)
    contexto = {
        "form": form,
        "lote": lote,
        "minimo": vencimiento_minimo(lote),
        "derivados": lote.derivados.select_related("producto").order_by("codigo"),
        "correcciones": correcciones_de_lote(lote),
    }
    return render(request, "inventario/lote_corregir.html", contexto)


def _legible(valor):
    return valor.strftime("%d/%m/%Y") if hasattr(valor, "strftime") else str(valor).lower()


@operador_de_bodega
def trasladar(request, lote_id, ubicacion_id):
    """Traslado interno de un lote desde la zona donde está hacia otra de la bodega (RF-19)."""
    existencia = get_object_or_404(
        Existencia.objects.select_related("lote__producto", "ubicacion"),
        lote_id=lote_id,
        ubicacion_id=ubicacion_id,
        cantidad__gt=0,
    )
    form = TrasladoForm(
        request.POST if request.method == "POST" else None,
        origen=existencia.ubicacion,
        unidad=existencia.lote.producto.unidad_medida,
        initial={"cantidad": existencia.cantidad},
    )
    if request.method == "POST" and form.is_valid():
        try:
            movimiento = trasladar_entre_zonas(
                lote=existencia.lote,
                origen=existencia.ubicacion,
                usuario=request.user,
                ip=ip_de(request),
                **form.cleaned_data,
            )
        except ErrorInventario as error:
            form.add_error(None, str(error))
        else:
            messages.success(
                request,
                f"Se trasladaron {unidades.formatear(movimiento.cantidad, existencia.lote)} del "
                f"lote {existencia.lote.codigo} a {movimiento.ubicacion_destino.nombre}.",
            )
            return redirect("inventario:existencias")
    return render(
        request, "inventario/traslado_form.html", {"form": form, "existencia": existencia}
    )
