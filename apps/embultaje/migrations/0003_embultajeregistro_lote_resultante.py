# Embultaje con cambio de producto: el registro guarda el lote resultante.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('embultaje', '0002_pedido_pedidolinea_alistamientodetalle_and_more'),
        ('inventario', '0003_embultaje_con_cambio_de_producto'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='embultajeregistro',
            name='embultaje_registro_origen_distinto_destino',
        ),
        migrations.AddField(
            model_name='embultajeregistro',
            name='lote_resultante',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='registros_embultaje_resultante', to='inventario.lote'),
        ),
        migrations.AddConstraint(
            model_name='embultajeregistro',
            constraint=models.CheckConstraint(condition=models.Q(('lote_resultante', models.F('lote')), _negated=True), name='embultaje_registro_resultante_distinto'),
        ),
        migrations.AddConstraint(
            model_name='embultajeregistro',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('ubicacion_origen', models.F('ubicacion_destino')), _negated=True), ('lote_resultante__isnull', False), _connector='OR'), name='embultaje_registro_origen_distinto_destino'),
        ),
    ]
