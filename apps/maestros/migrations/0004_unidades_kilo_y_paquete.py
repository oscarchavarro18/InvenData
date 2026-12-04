"""Dos unidades de medida: kilogramo y paquete.

- La libra deja de existir: un producto que estuviera por libra pasa a kilogramo (media libra
  se registra como 0,50 kg). Solo pudo haberse usado en el piloto, que se restablece al
  publicar esta versión, así que sus cantidades no se convierten.
- Un producto por paquete no se transforma: la transformación es un proceso con merma y solo
  aplica a lo que se pesa. Se desmarca en los paquetes que ya lo tuvieran.

Ambos ajustes de datos van antes de las restricciones que los exigen en la base.
"""

from django.db import migrations, models


def ajustar_productos(apps, schema_editor):
    Producto = apps.get_model("maestros", "Producto")
    Producto.objects.filter(unidad_medida="LB").update(unidad_medida="KG")
    Producto.objects.filter(unidad_medida="PAQUETE", admite_transformacion=True).update(
        admite_transformacion=False
    )


class Migration(migrations.Migration):
    dependencies = [
        ("maestros", "0003_parametro_tolerancia_balance"),
    ]

    operations = [
        migrations.RunPython(ajustar_productos, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name="producto",
            name="producto_unidad_valida",
        ),
        migrations.AlterField(
            model_name="producto",
            name="unidad_medida",
            field=models.CharField(
                choices=[("KG", "Kilogramo"), ("PAQUETE", "Paquete")], max_length=10
            ),
        ),
        migrations.AddConstraint(
            model_name="producto",
            constraint=models.CheckConstraint(
                condition=models.Q(("unidad_medida__in", ["KG", "PAQUETE"])),
                name="producto_unidad_valida",
            ),
        ),
        migrations.AddConstraint(
            model_name="producto",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("admite_transformacion", True), ("unidad_medida", "PAQUETE"), _negated=True
                ),
                name="producto_paquete_sin_transformacion",
            ),
        ),
    ]
