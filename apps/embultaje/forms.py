"""Formularios de embultaje. Validan lo que escribe la persona; las reglas de negocio
(lote disponible, existencia, ubicaciones...) las aplica el servicio."""

from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.core.forms import EstiloMixin, SelectorProducto, campo_cantidad
from apps.inventario.models import EstadoProducto
from apps.maestros import unidades
from apps.maestros.models import Cliente, Producto, TipoUbicacion, Ubicacion, UnidadMedida

MINIMO_KG = Decimal("0.01")


class RegistroForm(EstiloMixin, forms.Form):
    """Una tanda embultada: por bultos (cantidad × peso) o con el total digitado (RN-26).

    Si al embultar el producto cambia (recorte fresco que queda congelado), se elige el
    producto resultante con su estado y vencimiento; si no, se deja «sin cambio».
    """

    producto_resultante = forms.ModelChoiceField(
        label="Se convierte en",
        queryset=Producto.objects.none(),
        required=False,
        empty_label="Sin cambio de producto",
    )
    estado_producto_resultante = forms.ChoiceField(
        label="Estado del producto resultante",
        choices=EstadoProducto.choices,
        initial=EstadoProducto.CONGELADO,
        required=False,
    )
    vencimiento_resultante = forms.DateField(
        label="Vence (producto resultante)",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    ubicacion_destino = forms.ModelChoiceField(label="Destino", queryset=Ubicacion.objects.none())
    usa_calculo_bultos = forms.BooleanField(
        label="Calcular por bultos (genera bultos numerados)", required=False
    )
    cantidad_bultos = forms.IntegerField(
        label="Cantidad de bultos", required=False, min_value=1, max_value=32767
    )
    peso_por_bulto = forms.DecimalField(
        label="Peso por bulto (kg)",
        required=False,
        max_digits=10,
        decimal_places=2,
        min_value=MINIMO_KG,
    )
    total_kilos = forms.DecimalField(
        label="Total embultado (kg)",
        required=False,
        max_digits=10,
        decimal_places=2,
        min_value=MINIMO_KG,
    )

    def __init__(self, *args, origen, lote, **kwargs):
        super().__init__(*args, **kwargs)
        # La misma ubicación de origen se ofrece: sirve cuando el producto cambia, porque lo
        # embultado queda en otro lote. Sin cambio, el servicio pide otra zona.
        destinos = (
            Ubicacion.objects.filter(activo=True)
            .exclude(tipo=TipoUbicacion.PUNTO_VENTA)
            .order_by("codigo")
        )
        destino = self.fields["ubicacion_destino"]
        destino.queryset = destinos
        destino.label_from_instance = lambda ubicacion: ubicacion.nombre
        destino.initial = (
            destinos.filter(tipo=TipoUbicacion.ZONA_BULTOS).first()
            or destinos.exclude(pk=origen.pk).first()
        )
        resultante = self.fields["producto_resultante"]
        resultante.queryset = (
            Producto.objects.filter(activo=True, unidad_medida=UnidadMedida.KG)
            .exclude(pk=lote.producto_id)
            .order_by("codigo")
        )
        resultante.label_from_instance = lambda p: f"{p.codigo} · {p.nombre}"
        self.fields["vencimiento_resultante"].initial = lote.fecha_vencimiento
        self.fields[
            "vencimiento_resultante"
        ].help_text = "Por defecto, el vencimiento del lote. Ajústelo si al congelarse dura más."

    def clean(self):
        datos = super().clean()
        if datos.get("producto_resultante") is None:
            datos["estado_producto_resultante"] = datos["vencimiento_resultante"] = None
        if datos.get("usa_calculo_bultos"):
            for campo in ("cantidad_bultos", "peso_por_bulto"):
                if datos.get(campo) is None and campo not in self.errors:
                    self.add_error(campo, "Obligatorio al calcular por bultos.")
            datos["total_kilos"] = None  # se calcula: cantidad × peso
        else:
            if datos.get("total_kilos") is None and "total_kilos" not in self.errors:
                self.add_error("total_kilos", "Indique el total embultado.")
            datos["cantidad_bultos"] = datos["peso_por_bulto"] = None
        return datos


class PedidoForm(EstiloMixin, forms.Form):
    cliente = forms.ModelChoiceField(queryset=Cliente.objects.filter(activo=True))
    fecha = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=timezone.localdate,
    )


class LineaPedidoForm(EstiloMixin, forms.Form):
    """Un producto del pedido, en su unidad: kilos con decimales o paquetes enteros."""

    producto = forms.ModelChoiceField(
        queryset=Producto.objects.filter(activo=True), widget=SelectorProducto
    )
    cantidad_solicitada = forms.DecimalField(
        label="Cantidad",
        max_digits=10,
        decimal_places=2,
        min_value=MINIMO_KG,
        widget=forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}),
    )

    def clean(self):
        datos = super().clean()
        producto, cantidad = datos.get("producto"), datos.get("cantidad_solicitada")
        if producto is not None and cantidad is not None:
            error = unidades.problema(cantidad, producto)
            if error:
                self.add_error("cantidad_solicitada", error)
        return datos


class AsignacionForm(EstiloMixin, forms.Form):
    """Elegir a mano un lote para una línea; el primero de la lista es el sugerido por FIFO."""

    candidato = forms.ChoiceField(label="Lote y ubicación")
    cantidad = forms.DecimalField()  # se reemplaza según la unidad del producto
    justificacion = forms.CharField(
        label="Justificación si no usa el sugerido",
        max_length=500,
        required=False,
    )

    def __init__(self, *args, candidatos, producto, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cantidad"] = campo_cantidad(producto.unidad_medida)
        self.fields["cantidad"].widget.attrs["class"] = "form-control"
        self.order_fields(["candidato", "cantidad", "justificacion"])
        self.candidatos = {c.clave: c for c in candidatos}
        self.fields["candidato"].choices = [
            (
                c.clave,
                f"{c.lote.codigo} · {c.ubicacion.nombre} · "
                f"{unidades.formatear(c.disponible, producto)}"
                + (" (sugerido FIFO)" if i == 0 else ""),
            )
            for i, c in enumerate(candidatos)
        ]

    def clean_candidato(self):
        return self.candidatos[self.cleaned_data["candidato"]]


class AnulacionForm(EstiloMixin, forms.Form):
    observacion = forms.CharField(
        label="Motivo de la anulación", max_length=500, widget=forms.Textarea(attrs={"rows": 2})
    )
