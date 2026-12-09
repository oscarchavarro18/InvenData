"""Formularios del levantamiento de inventario inicial. Las reglas las aplica el servicio.

Lo contado se escribe en la unidad del producto elegido: kilos o paquetes enteros. La
lista de productos lleva la unidad de cada uno para que la pantalla ajuste la etiqueta del
campo y oculte lo que no aplica a los paquetes (embultado y bultos); sin JavaScript el
formulario valida igual.
"""

from decimal import Decimal

from django import forms

from apps.core.forms import EstiloMixin, SelectorProducto
from apps.inventario.models import EstadoLote, EstadoProducto
from apps.maestros import unidades
from apps.maestros.models import Producto

MINIMO = Decimal("0.01")


def _productos():
    return Producto.objects.filter(activo=True).order_by("nombre")


class CampoProducto(forms.ModelChoiceField):
    widget = SelectorProducto

    def label_from_instance(self, producto):
        return f"{producto.codigo} · {producto.nombre} ({unidades.simbolo(producto)})"


class ConteoForm(EstiloMixin, forms.Form):
    """Base de una fila contada: el producto y cuánto hay, en su unidad."""

    producto = CampoProducto(queryset=_productos())
    cantidad = forms.DecimalField(
        label="Cantidad",
        max_digits=10,
        decimal_places=2,
        min_value=MINIMO,
        help_text="En la unidad del producto: kilos o paquetes.",
        widget=forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}),
    )

    def clean(self):
        datos = super().clean()
        producto, cantidad = datos.get("producto"), datos.get("cantidad")
        if producto is not None and cantidad is not None:
            error = unidades.problema(cantidad, producto)
            if error:
                self.add_error("cantidad", error)
        return datos


class LoteContadoForm(ConteoForm):
    """Un lote que ya estaba en la zona de bodega al arrancar (RF-62)."""

    estado_producto = forms.ChoiceField(label="Estado", choices=EstadoProducto.choices)
    fecha_vencimiento = forms.DateField(
        label="Vence", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    estado_lote_resultante = forms.ChoiceField(
        label="¿Ya está embultado?",
        choices=[
            (EstadoLote.DISPONIBLE, "No: producto crudo o en caja"),
            (EstadoLote.EMBULTADO, "Sí: ya está en bultos"),
        ],
    )
    cantidad_bultos = forms.IntegerField(
        label="Bultos (si ya está embultado)", required=False, min_value=0, max_value=32767
    )
    field_order = [
        "producto",
        "estado_producto",
        "fecha_vencimiento",
        "cantidad",
        "estado_lote_resultante",
        "cantidad_bultos",
    ]

    def clean(self):
        datos = super().clean()
        producto = datos.get("producto")
        if producto is not None and not producto.admite_merma:
            # Lo que va por paquete no se embulta: nace siempre disponible y sin bultos.
            datos["estado_lote_resultante"] = EstadoLote.DISPONIBLE
        if datos.get("estado_lote_resultante") != EstadoLote.EMBULTADO:
            datos["cantidad_bultos"] = None  # solo informa cuando ya está embultado
        return datos


class ProductoContadoForm(ConteoForm):
    """Un producto que ya estaba en la vitrina del punto de venta al arrancar (SN-09)."""
