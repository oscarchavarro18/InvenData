"""Formularios del conteo físico y de los ajustes y reversos de gerencia."""

from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.core.forms import EstiloMixin, SelectorProducto, campo_cantidad
from apps.inventario.models import MotivoAjuste
from apps.maestros import unidades
from apps.maestros.models import Producto, Ubicacion
from apps.puntoventa.models import SentidoMovimientoPdv


class ConteoForm(EstiloMixin, forms.Form):
    ubicacion = forms.ModelChoiceField(label="Ubicación", queryset=Ubicacion.objects.none())
    fecha = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        initial=timezone.localdate,
    )

    def __init__(self, *args, ubicaciones, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ubicacion"].queryset = ubicaciones
        self.fields["ubicacion"].label_from_instance = lambda u: u.nombre


class LineaConteoForm(EstiloMixin, forms.Form):
    """Un producto y cuántos bultos o cajas se contaron (RF-51). Filas vacías se ignoran."""

    producto = forms.ModelChoiceField(
        label="Producto",
        queryset=Producto.objects.filter(activo=True).order_by("nombre"),
        required=False,
    )
    cantidad_bultos = forms.IntegerField(label="Bultos o cajas", required=False, min_value=0)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            campo.widget.attrs["aria-label"] = campo.label

    def clean(self):
        datos = super().clean()
        producto, bultos = datos.get("producto"), datos.get("cantidad_bultos")
        if producto and bultos is None and "cantidad_bultos" not in self.errors:
            self.add_error("cantidad_bultos", "Indique cuántos bultos o cajas se contaron.")
        if bultos is not None and not producto:
            self.add_error("producto", "Elija el producto.")
        return datos


LineaConteoFormSet = forms.formset_factory(LineaConteoForm, extra=8, max_num=100)


class AjusteForm(EstiloMixin, forms.Form):
    """Ajuste manual del Gerente (RF-53): sentido, cantidad, motivo y justificación.

    En bodega el lote ya dice su producto: con `unidad` la cantidad se pide en esa unidad
    (kilos con decimales o paquetes enteros).
    """

    sentido = forms.ChoiceField(
        label="Sentido",
        choices=[
            (SentidoMovimientoPdv.SALIDA, "Resta (pérdida, vencimiento, error...)"),
            (SentidoMovimientoPdv.ENTRADA, "Suma (sobrante, error...)"),
        ],
    )
    cantidad = forms.DecimalField(
        label="Cantidad",
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        widget=forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}),
    )
    motivo = forms.ChoiceField(label="Motivo", choices=MotivoAjuste.choices)
    observacion = forms.CharField(
        label="Justificación", max_length=500, widget=forms.Textarea(attrs={"rows": 3})
    )

    def __init__(self, *args, unidad=None, **kwargs):
        super().__init__(*args, **kwargs)
        if unidad is not None:
            self.fields["cantidad"] = campo_cantidad(unidad)
            self.fields["cantidad"].widget.attrs["class"] = "form-control"
            self.order_fields(["sentido", "cantidad", "motivo", "observacion"])


class AjustePdvForm(AjusteForm):
    """En el PDV se elige el producto: un sobrante puede ser de uno que no estaba. La
    cantidad va en la unidad del producto elegido."""

    producto = forms.ModelChoiceField(
        label="Producto",
        queryset=Producto.objects.filter(activo=True).order_by("nombre"),
        widget=SelectorProducto,
    )
    field_order = ["producto", "sentido", "cantidad", "motivo", "observacion"]

    def clean(self):
        datos = super().clean()
        producto, cantidad = datos.get("producto"), datos.get("cantidad")
        if producto is not None and cantidad is not None:
            error = unidades.problema(cantidad, producto)
            if error:
                self.add_error("cantidad", error)
        return datos


class ReversoForm(EstiloMixin, forms.Form):
    observacion = forms.CharField(
        label="Por qué se reversa", max_length=500, widget=forms.Textarea(attrs={"rows": 3})
    )
