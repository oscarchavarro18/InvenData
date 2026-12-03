from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Perfil, Usuario
from apps.inventario.models import Lote
from apps.maestros.models import CategoriaProducto, Producto, Proveedor, Ubicacion
from apps.recepcion.models import DocumentoProveedor, DocumentoProveedorLinea


@pytest.fixture
def punto_venta(db):
    return Ubicacion.objects.create(codigo="PDV-01", nombre="Punto de venta 1", tipo="PUNTO_VENTA")


@pytest.fixture
def bodega(db):
    return Ubicacion.objects.create(
        codigo="SOST-01", nombre="Cuarto de sostenimiento", tipo="SOSTENIMIENTO"
    )


@pytest.fixture
def tunel(db):
    return Ubicacion.objects.create(
        codigo="TUN-01", nombre="Túnel de congelación 1", tipo="TUNEL_CONGELACION"
    )


@pytest.fixture
def gerente(db):
    return Usuario.objects.create_superuser(
        "gerente", "ClaveSegura123", nombre_completo="Gerente de prueba"
    )


@pytest.fixture
def jefe_bodega(db):
    return Usuario.objects.create_user(
        "jefe",
        "ClaveSegura123",
        nombre_completo="Jefe de prueba",
        perfil=Perfil.objects.get(codigo="JEFE_BODEGA"),
    )


@pytest.fixture
def admin_pdv(punto_venta):
    """Administrador de punto de venta: solo su ubicación, nunca la bodega (RN-06)."""
    return Usuario.objects.create_user(
        "admin_pdv",
        "ClaveSegura123",
        nombre_completo="Administrador de prueba",
        perfil=Perfil.objects.get(codigo="ADMIN_PDV"),
        ubicacion=punto_venta,
    )


@pytest.fixture
def consulta(db):
    return Usuario.objects.create_user(
        "consulta",
        "ClaveSegura123",
        nombre_completo="Consulta de prueba",
        perfil=Perfil.objects.get(codigo="CONSULTA"),
    )


@pytest.fixture
def producto(db):
    categoria = CategoriaProducto.objects.create(nombre="Pollo")
    return Producto.objects.create(
        codigo="POL-001", nombre="Pechuga", unidad_medida="KG", categoria=categoria
    )


@pytest.fixture
def producto_paquete(db):
    """Producto que se cuenta en paquetes enteros, sin merma (salsa)."""
    categoria, _ = CategoriaProducto.objects.get_or_create(nombre="Salsas")
    return Producto.objects.create(
        codigo="SAL-001", nombre="Crema marinera", unidad_medida="PAQUETE", categoria=categoria
    )


@pytest.fixture
def lote_de(db):
    """Fábrica de lotes sin recepción detrás (origen inventario inicial), de cualquier producto:
    sirve para probar productos por paquete."""

    def crear(producto, codigo="L-PAQ-01", **extra):
        datos = {
            "codigo": codigo,
            "origen": "INVENTARIO_INICIAL",
            "producto": producto,
            "estado_producto": "FRESCO",
            "fecha_vencimiento": timezone.localdate() + timedelta(days=60),
            **extra,
        }
        return Lote.objects.create(**datos)

    return crear


@pytest.fixture
def linea(producto):
    proveedor = Proveedor.objects.create(
        tipo_documento="NIT", numero_documento="900123456", razon_social="Avícola del Huila"
    )
    documento = DocumentoProveedor.objects.create(
        proveedor=proveedor,
        tipo_documento="FACTURA",
        numero_documento="F-100",
        fecha=date(2026, 10, 1),
    )
    return DocumentoProveedorLinea.objects.create(
        documento_proveedor=documento, producto=producto, cantidad=Decimal("100")
    )


@pytest.fixture
def datos_lote(producto):
    """Campos comunes que todo lote necesita, sin importar su origen.

    El vencimiento se cuenta desde hoy: con una fecha fija, el lote «vigente» de las pruebas
    terminaría vencido con el paso del calendario.
    """
    return {
        "producto": producto,
        "estado_producto": "FRESCO",
        "fecha_vencimiento": timezone.localdate() + timedelta(days=60),
    }


@pytest.fixture
def lote(linea, datos_lote):
    """Lote de recepción: el caso normal."""
    return Lote.objects.create(
        codigo="L-000001", origen="RECEPCION", documento_proveedor_linea=linea, **datos_lote
    )
