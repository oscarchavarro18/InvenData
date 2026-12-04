"""Formularios de embultaje. Validan lo que escribe la persona; las reglas de negocio
(lote disponible, existencia, ubicaciones...) las aplica el servicio."""

from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.core.forms import EstiloMixin, SelectorProducto, campo_cantidad
from apps.maestros import unidades
from apps.maestros.models import Cliente, Producto, TipoUbicacion, Ubicacion

MINIMO_KG = Decimal("0.01")


class RegistroForm(EstiloMixin, forms.Form):
    """Una tanda embultada: por bultos (cantidad × peso) o con el total digitado (RN-26)."""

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

    def __init__(self, *args, origen, **kwargs):
        super().__init__(*args, **kwargs)
        destinos = (
            Ubicacion.objects.filter(activo=True)
            .exclude(tipo=TipoUbicacion.PUNTO_VENTA)
            .exclude(pk=origen.pk)
            .order_by("codigo")
        )
        destino = self.fields["ubicacion_destino"]
        destino.queryset = destinos
        destino.label_from_instance = lambda ubicacion: ubicacion.nombre
        destino.initial = destinos.filter(tipo=TipoUbicacion.ZONA_BULTOS).first()

    def clean(self):
        datos = super().clean()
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
