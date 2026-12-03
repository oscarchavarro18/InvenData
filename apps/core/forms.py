"""Piezas comunes de formularios: dan a cada campo las clases de estilo de la interfaz."""

from decimal import Decimal

from django import forms


class EstiloMixin:
    """Pone la clase de estilo adecuada a cada campo (texto, lista o casilla)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            if isinstance(campo.widget, forms.CheckboxInput):
                clase = "form-check-input"
            elif isinstance(campo.widget, forms.Select):
                clase = "form-select"
            else:
                clase = "form-control"
            campo.widget.attrs["class"] = clase


def campo_cantidad(unidad, etiqueta="Cantidad", **opciones):
    """Campo de cantidad en la unidad del producto: «Cantidad (kg)» o «Cantidad (paquetes)».

    Los kilos admiten dos decimales desde 0,01; los paquetes, enteros desde 1.
    """
    from apps.maestros import unidades  # aquí, para no atar los formularios base a maestros

    cifras = unidades.decimales(unidad)
    paso = unidades.minimo(unidad)
    return forms.DecimalField(
        label=f"{etiqueta} ({unidades.simbolo(unidad)})",
        max_digits=10,
        decimal_places=cifras,
        min_value=paso,
        error_messages={
            "max_decimal_places": unidades.problema(Decimal("0.5"), unidad)
            or "Use como máximo dos decimales.",
        },
        widget=forms.NumberInput(
            attrs={"step": str(paso), "inputmode": "numeric" if cifras == 0 else "decimal"}
        ),
        **opciones,
    )


class SelectorProducto(forms.Select):
    """Lista de productos que marca la unidad de cada uno (data-unidad, data-simbolo).

    Con eso la pantalla ajusta la etiqueta de la cantidad («Cantidad (paquetes)») y pide
    enteros cuando el producto va por paquete. El servidor valida igual.
    """

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        from apps.maestros import unidades

        opcion = super().create_option(name, value, label, selected, index, subindex, attrs)
        producto = getattr(value, "instance", None)
        if producto is not None:
            opcion["attrs"]["data-unidad"] = producto.unidad_medida
            opcion["attrs"]["data-simbolo"] = unidades.simbolo(producto)
        return opcion
