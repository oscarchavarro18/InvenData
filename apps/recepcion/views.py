"""Pantallas de recepción de producto (M2).

Leer es abierto a todo perfil menos el administrador de punto de venta, que nunca ve la
bodega (RN-06); crear documentos, lotes y pesadas y cerrar el documento exige perfil de
gerente o jefe de bodega (RF-02).
"""

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.auditoria.models import AccionAuditoria
from apps.auditoria.servicios import instantanea, ip_de, registrar
from apps.core.permisos import acceso_bodega, operador_de_recepcion
from apps.inventario.models import Lote
from apps.maestros import unidades
from apps.recepcion.forms import ConteoForm, DocumentoForm, LineaForm, LoteForm, TandaForm
from apps.recepcion.models import (
    DocumentoProveedor,
    DocumentoProveedorLinea,
    EstadoDocumento,
    Recepcion,
)
from apps.recepcion.servicios import (
    CERO,
    RecepcionInvalida,
    agregar_linea,
    cerrar_documento,
    crear_documento,
    crear_lote_recepcion,
    eliminar_linea,
    eliminar_lote_sin_pesadas,
    quitar_tanda,
    registrar_conteo_paquetes,
    registrar_pesada,
)


@acceso_bodega
def documento_lista(request):
    documentos = DocumentoProveedor.objects.select_related("proveedor").annotate(
        n_lineas=Count("lineas")
    )
    return render(request, "recepcion/documento_lista.html", {"documentos": documentos})


def _registrar(request, objeto, accion, *, anterior=None, registro_id=None):
    """Deja constancia en auditoría de lo que hizo la persona sobre un registro (RF-10).

    Al anular (borrar) se pasa el id aparte, porque el objeto ya no lo conserva, y no hay
    valor nuevo. Siempre se llama dentro de la misma transacción que la acción.
    """
    if accion != AccionAuditoria.ANULAR:
        objeto.refresh_from_db()  # lo que quedó guardado (decimales con dos cifras, código...)
    registrar(
        usuario=request.user,
        entidad=objeto._meta.db_table,
        registro_id=registro_id or objeto.pk,
        accion=accion,
        valor_anterior=anterior,
        valor_nuevo=None if accion == AccionAuditoria.ANULAR else instantanea(objeto),
        ip=ip_de(request),
    )


def _con_rastro(request, servicio):
    """Envuelve un servicio que crea un registro: lo crea y deja su rastro, todo o nada."""

    def ejecutar(**datos):
        with transaction.atomic():
            objeto = servicio(**datos)
            _registrar(request, objeto, AccionAuditoria.CREAR)
        return objeto

    return ejecutar


@operador_de_recepcion
def documento_crear(request):
    form = DocumentoForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                documento = crear_documento(**form.cleaned_data)
                _registrar(request, documento, AccionAuditoria.CREAR)
        except RecepcionInvalida as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, "Documento creado. Agregue ahora sus líneas.")
            return redirect("recepcion:documento_detalle", pk=documento.pk)
    return render(request, "recepcion/documento_form.html", {"form": form})


def _filas_del_documento(documento, con_formularios=False):
    """Una fila por línea, con sus lotes y tandas y lo recibido contra lo declarado.

    Con el documento abierto, lo recibido y la diferencia se calculan en vivo; ya cerrado,
    se muestran los valores congelados al cierre (RF-15).
    Con `con_formularios`, cada línea trae su formulario de nuevo lote (el de pesada se dibuja
    a mano en la plantilla con las mismas listas para todos los lotes, así no consulta la base
    una vez por lote).
    """
    tandas = Recepcion.objects.select_related("tipo_embalaje", "ubicacion_destino")
    lotes = Lote.objects.order_by("codigo").prefetch_related(Prefetch("tandas", queryset=tandas))
    lineas = documento.lineas.select_related("producto").prefetch_related(
        Prefetch("lotes", queryset=lotes)
    )
    cerrado = documento.estado == EstadoDocumento.CERRADO

    filas = []
    for linea in lineas:
        detalle_lotes = []
        recibido = CERO
        for lote in linea.lotes.all():
            lista = list(lote.tandas.all())
            total = sum((t.cantidad for t in lista), CERO)
            recibido += total
            detalle_lotes.append({"lote": lote, "tandas": lista, "total": total})
        if cerrado:
            recibido, diferencia = linea.cantidad_recibida, linea.diferencia_kg
        else:
            diferencia = linea.cantidad - recibido
        fila = {
            "linea": linea,
            "lotes": detalle_lotes,
            "recibido": recibido,
            "diferencia": diferencia,
        }
        if con_formularios:
            fila["lote_form"] = LoteForm(auto_id=f"id_%s_l{linea.pk}")
        filas.append(fila)
    return filas


def _pendientes_de_cierre(filas):
    """Lo que conviene revisar antes de cerrar: (impiden, avisan)."""
    impiden, avisan = [], []
    for fila in filas:
        producto = fila["linea"].producto
        if not fila["lotes"]:
            cero = unidades.formatear(CERO, producto)
            avisan.append(f"{producto.nombre} no tiene lotes: se cerrará con {cero} recibidos.")
        for item in fila["lotes"]:
            if not item["tandas"]:
                que = "conteos" if producto.por_paquete else "pesadas"
                impiden.append(f"El lote {item['lote'].codigo} no tiene {que}.")
    if filas and all(not f["lotes"] for f in filas):
        impiden.append("Todavía no hay nada recibido.")
    return impiden, avisan


@acceso_bodega
def documento_detalle(request, pk):
    documento = get_object_or_404(DocumentoProveedor.objects.select_related("proveedor"), pk=pk)
    abierto = documento.estado == EstadoDocumento.ABIERTO
    puede_operar = abierto and request.user.puede_operar_recepcion
    filas = _filas_del_documento(documento, con_formularios=puede_operar)
    contexto = {
        "documento": documento,
        "filas": filas,
        "puede_operar": puede_operar,
        "linea_form": LineaForm() if puede_operar else None,
    }
    if puede_operar:
        # `.all()` consulta de nuevo en cada visita: el queryset de la clase se comparte entre
        # peticiones y, si se iterara directo, guardaría su resultado y un embalaje o una
        # ubicación creados después no aparecerían hasta reiniciar el servidor.
        contexto.update(
            embalajes=TandaForm.base_fields["tipo_embalaje"].queryset.all(),
            destinos=TandaForm.base_fields["ubicacion_destino"].queryset.all(),
        )
        contexto["taras"] = {str(e.pk): str(e.peso_tara) for e in contexto["embalajes"]}
    if puede_operar:
        impiden, avisan = _pendientes_de_cierre(filas)
        contexto.update(impiden_cierre=impiden, avisos_cierre=avisan)
    return render(request, "recepcion/documento_detalle.html", contexto)


def _errores_como_mensajes(request, form):
    for campo, errores in form.errors.items():
        etiqueta = ""
        if campo in form.fields:
            etiqueta = form.fields[campo].label or campo.capitalize()
        for error in errores:
            messages.error(request, f"{etiqueta}: {error}" if etiqueta else error)


def _aplicar(request, form, accion, exito):
    """Ejecuta `accion(**datos)` si el formulario es válido y avisa del resultado."""
    if not form.is_valid():
        _errores_como_mensajes(request, form)
        return
    try:
        accion(**form.cleaned_data)
    except RecepcionInvalida as error:
        messages.error(request, str(error))
    else:
        messages.success(request, exito)


def _volver(documento_id, ancla=""):
    """Vuelve al detalle del documento, posicionado en la línea o el lote trabajado."""
    url = reverse("recepcion:documento_detalle", args=[documento_id])
    return redirect(f"{url}#{ancla}" if ancla else url)


@operador_de_recepcion
@require_POST
def linea_agregar(request, pk):
    documento = get_object_or_404(DocumentoProveedor, pk=pk)
    _aplicar(
        request,
        LineaForm(request.POST),
        _con_rastro(request, lambda **d: agregar_linea(documento=documento, **d)),
        "Línea agregada.",
    )
    return _volver(documento.pk)


@operador_de_recepcion
@require_POST
def linea_eliminar(request, pk):
    linea = get_object_or_404(DocumentoProveedorLinea, pk=pk)
    anterior, linea_id = instantanea(linea), linea.pk
    try:
        with transaction.atomic():
            eliminar_linea(linea=linea)
            _registrar(
                request, linea, AccionAuditoria.ANULAR, anterior=anterior, registro_id=linea_id
            )
    except RecepcionInvalida as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Línea eliminada.")
    return _volver(linea.documento_proveedor_id)


@operador_de_recepcion
@require_POST
def lote_crear(request, pk):
    linea = get_object_or_404(DocumentoProveedorLinea, pk=pk)
    _aplicar(
        request,
        LoteForm(request.POST),
        _con_rastro(request, lambda **d: crear_lote_recepcion(linea=linea, **d)),
        "Lote creado. Registre ahora lo recibido.",
    )
    return _volver(linea.documento_proveedor_id, f"linea-{linea.pk}")


@operador_de_recepcion
@require_POST
def lote_eliminar(request, pk):
    lote = get_object_or_404(Lote.objects.select_related("documento_proveedor_linea"), pk=pk)
    linea = lote.documento_proveedor_linea
    anterior, lote_id = instantanea(lote), lote.pk
    try:
        with transaction.atomic():
            eliminar_lote_sin_pesadas(lote=lote)
            _registrar(
                request, lote, AccionAuditoria.ANULAR, anterior=anterior, registro_id=lote_id
            )
    except RecepcionInvalida as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Lote eliminado.")
    return _volver(linea.documento_proveedor_id, f"linea-{linea.pk}")


@operador_de_recepcion
@require_POST
def tanda_quitar(request, pk):
    """Quita una pesada o un conteo registrado por error, con su rastro en auditoría."""
    tanda = get_object_or_404(
        Recepcion.objects.select_related("lote__producto", "lote__documento_proveedor_linea"),
        pk=pk,
    )
    lote = tanda.lote
    documento_id = lote.documento_proveedor_linea.documento_proveedor_id
    que = "Conteo quitado" if lote.producto.por_paquete else "Pesada quitada"
    anterior, tanda_id = instantanea(tanda), tanda.pk
    try:
        with transaction.atomic():
            quitar_tanda(tanda=tanda)
            _registrar(
                request, tanda, AccionAuditoria.ANULAR, anterior=anterior, registro_id=tanda_id
            )
    except RecepcionInvalida as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"{que} del lote {lote.codigo}.")
    return _volver(documento_id, f"lote-{lote.pk}")


@operador_de_recepcion
@require_POST
def pesada_registrar(request, pk):
    return _registrar_tanda(
        request, pk, TandaForm, registrar_pesada, "Pesada registrada en el lote {codigo}."
    )


@operador_de_recepcion
@require_POST
def conteo_registrar(request, pk):
    """Paquetes recibidos de un lote de producto por paquete: se cuentan, no se pesan."""
    return _registrar_tanda(
        request, pk, ConteoForm, registrar_conteo_paquetes, "Conteo registrado en el lote {codigo}."
    )


def _registrar_tanda(request, pk, formulario, servicio, exito):
    lote = get_object_or_404(
        Lote.objects.select_related("documento_proveedor_linea", "producto"), pk=pk
    )
    if lote.documento_proveedor_linea_id is None:
        messages.error(request, "Solo se reciben lotes que vienen de una recepción.")
        return redirect("recepcion:documento_lista")
    _aplicar(
        request,
        formulario(request.POST),
        _con_rastro(request, lambda **d: servicio(lote=lote, usuario=request.user, **d)),
        exito.format(codigo=lote.codigo),
    )
    return _volver(lote.documento_proveedor_linea.documento_proveedor_id, f"lote-{lote.pk}")


@operador_de_recepcion
@require_POST
def documento_cerrar(request, pk):
    documento = get_object_or_404(DocumentoProveedor, pk=pk)
    anterior = instantanea(documento)
    try:
        with transaction.atomic():
            movimientos = cerrar_documento(documento=documento, usuario=request.user)
            documento.refresh_from_db()
            _registrar(request, documento, AccionAuditoria.MODIFICAR, anterior=anterior)
    except RecepcionInvalida as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            f"Documento cerrado. Se registraron {len(movimientos)} movimientos de recepción "
            "y el producto ya está en la existencia.",
        )
    return _volver(documento.pk)
