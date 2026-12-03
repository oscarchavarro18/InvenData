"""Unidades de medida: cada producto vive en la suya, sin mezclar kilos con paquetes (RF-04)."""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.template import Context, Template
from django.urls import reverse

from apps.inventario.models import Existencia
from apps.inventario.servicios import registrar_movimiento
from apps.maestros import unidades
from apps.maestros.models import Producto
from apps.maestros.servicios import MaestroInvalido, validar_desactivacion

# --- Reglas y conversiones -----------------------------------------------------


@pytest.mark.parametrize(
    ("cantidad", "unidad", "texto"),
    [
        (Decimal("1234.5"), "KG", "1.234,50 kg"),
        (Decimal("20"), "PAQUETE", "20 paquetes"),
        (Decimal("1"), "PAQUETE", "1 paquete"),
        (Decimal("1500"), "PAQUETE", "1.500 paquetes"),
        (Decimal("0"), "KG", "0,00 kg"),
    ],
)
def test_cada_unidad_se_muestra_a_su_manera(cantidad, unidad, texto):
    assert unidades.formatear(cantidad, unidad) == texto


def test_los_paquetes_son_enteros_y_los_pesos_no():
    assert unidades.problema(Decimal("2.5"), "PAQUETE") == (
        "Los paquetes se cuentan en unidades enteras, sin decimales."
    )
    assert unidades.problema(Decimal("20"), "PAQUETE") is None
    assert unidades.problema(Decimal("2.5"), "KG") is None


def test_solo_lo_que_se_pesa_tiene_merma(producto, producto_paquete):
    assert unidades.admite_merma(producto)
    assert not unidades.admite_merma(producto_paquete)
    assert producto_paquete.por_paquete and not producto_paquete.admite_merma


def test_la_libra_ya_no_existe():
    """Media libra se registra como 0,50 kg: solo hay kilogramo y paquete."""
    from apps.maestros.models import UnidadMedida

    assert UnidadMedida.values == ["KG", "PAQUETE"]


def test_los_totales_nunca_mezclan_unidades():
    pares = [
        ("PAQUETE", Decimal("20")),
        ("KG", Decimal("10")),
        ("PAQUETE", None),
        ("KG", Decimal("2.5")),
    ]
    totales = unidades.totales(pares)
    assert list(totales.items()) == [("KG", Decimal("12.5")), ("PAQUETE", Decimal("20"))]
    assert unidades.formatear_totales(totales) == "12,50 kg · 20 paquetes"
    assert unidades.formatear_totales({}) == "Sin existencia"


def test_los_filtros_de_plantilla(producto_paquete):
    plantilla = Template(
        "{% load unidades %}{{ cantidad|en_unidad:producto }}|{{ vacio|en_unidad:producto }}|"
        "{{ totales|totales_por_unidad }}"
    )
    texto = plantilla.render(
        Context(
            {
                "cantidad": Decimal("20"),
                "vacio": None,
                "producto": producto_paquete,
                "totales": {"KG": Decimal("1.5"), "PAQUETE": Decimal("3")},
            }
        )
    )
    assert texto == "20 paquetes|—|1,50 kg · 3 paquetes"


def test_las_cifras_vacias_muestran_cero_en_kilos():
    from apps.maestros.templatetags.unidades import cifras_por_unidad

    assert cifras_por_unidad({}) == [
        {"valor": "0,00", "crudo": "0.00", "decimales": 2, "simbolo": "kg"}
    ]
    (paquete,) = cifras_por_unidad({"PAQUETE": Decimal("1")})
    assert (paquete["valor"], paquete["simbolo"], paquete["decimales"]) == ("1", "paquete", 0)


# --- El producto y su unidad ---------------------------------------------------


def test_un_paquete_no_admite_transformacion(client, gerente, producto):
    client.force_login(gerente)
    respuesta = client.post(
        reverse("maestros:producto_crear"),
        {
            "codigo": "sal-002",
            "nombre": "Salsa soya",
            "categoria": producto.categoria_id,
            "unidad_medida": "PAQUETE",
            "admite_transformacion": "on",
        },
    )
    assert (
        "solo para productos que se pesan"
        in respuesta.context["form"].errors["admite_transformacion"][0]
    )
    assert not Producto.objects.filter(codigo="SAL-002").exists()


def test_la_base_impide_transformar_paquetes(producto):
    with pytest.raises(IntegrityError), transaction.atomic():
        Producto.objects.create(
            codigo="SAL-009",
            nombre="Salsa",
            categoria=producto.categoria,
            unidad_medida="PAQUETE",
            admite_transformacion=True,
        )


def test_la_unidad_se_cambia_mientras_no_haya_historia(client, gerente, producto):
    client.force_login(gerente)
    client.post(
        reverse("maestros:producto_editar", args=[producto.pk]),
        {
            "codigo": producto.codigo,
            "nombre": producto.nombre,
            "categoria": producto.categoria_id,
            "unidad_medida": "PAQUETE",
        },
    )
    producto.refresh_from_db()
    assert producto.unidad_medida == "PAQUETE"


def test_la_unidad_no_cambia_si_ya_hay_movimientos(client, gerente, lote, bodega):
    """Cambiarla haría que las cantidades ya registradas significaran otra cosa."""
    registrar_movimiento(
        lote=lote, tipo="RECEPCION", cantidad="10", usuario=gerente, ubicacion_destino=bodega
    )
    producto = lote.producto
    client.force_login(gerente)
    url = reverse("maestros:producto_editar", args=[producto.pk])
    assert client.get(url).context["form"].fields["unidad_medida"].disabled
    client.post(
        url,
        {
            "codigo": producto.codigo,
            "nombre": "Pechuga entera",
            "categoria": producto.categoria_id,
            "unidad_medida": "PAQUETE",
        },
    )
    producto.refresh_from_db()
    assert (producto.nombre, producto.unidad_medida) == ("Pechuga entera", "KG")


def test_otro_perfil_no_cambia_la_unidad(client, jefe_bodega, producto):
    client.force_login(jefe_bodega)
    url = reverse("maestros:producto_editar", args=[producto.pk])
    assert client.post(url, {"unidad_medida": "PAQUETE"}).status_code == 403
    producto.refresh_from_db()
    assert producto.unidad_medida == "KG"


def test_desactivar_avisa_la_existencia_en_su_unidad(producto_paquete, lote_de, bodega):
    lote = lote_de(producto_paquete)
    Existencia.objects.create(lote=lote, ubicacion=bodega, cantidad=Decimal("20"))
    with pytest.raises(MaestroInvalido, match="todavía tiene 20 paquetes de existencia"):
        validar_desactivacion(producto_paquete)
    with pytest.raises(MaestroInvalido, match=r"existencia \(20 paquetes\)"):
        validar_desactivacion(bodega)


def test_la_lista_de_productos_muestra_cada_existencia_en_su_unidad(
    client, jefe_bodega, producto_paquete, producto, lote_de, bodega
):
    Existencia.objects.create(
        lote=lote_de(producto_paquete), ubicacion=bodega, cantidad=Decimal("20")
    )
    Existencia.objects.create(
        lote=lote_de(producto, "L-KG-01"), ubicacion=bodega, cantidad=Decimal("8.25")
    )
    client.force_login(jefe_bodega)
    contenido = client.get(reverse("maestros:producto_lista")).content.decode()
    assert "20 paquetes" in contenido
    assert "8,25 kg" in contenido
