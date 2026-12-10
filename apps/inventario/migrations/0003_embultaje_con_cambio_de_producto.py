# Embultaje con cambio de producto: origen de lote EMBULTAJE y movimientos
# CONSUMO_EMBULTAJE / PRODUCCION_EMBULTAJE. Solo amplía listas cerradas; no toca datos.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('inventario', '0002_movimiento_movimiento_reverso_es_ajuste_por_error_and_more'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='lote',
            name='lote_origen_valido',
        ),
        migrations.RemoveConstraint(
            model_name='lote',
            name='lote_origen_coherente',
        ),
        migrations.RemoveConstraint(
            model_name='movimiento',
            name='movimiento_tipo_valido',
        ),
        migrations.AlterField(
            model_name='lote',
            name='origen',
            field=models.CharField(choices=[('RECEPCION', 'Recepción'), ('TRANSFORMACION', 'Transformación'), ('INVENTARIO_INICIAL', 'Inventario inicial'), ('EMBULTAJE', 'Embultaje con cambio de producto')], max_length=20),
        ),
        migrations.AlterField(
            model_name='movimiento',
            name='tipo',
            field=models.CharField(choices=[('RECEPCION', 'Recepción'), ('TRASLADO_INTERNO', 'Traslado interno'), ('CONSUMO_TRANSFORMACION', 'Consumo por transformación'), ('PRODUCCION_TRANSFORMACION', 'Producción por transformación'), ('EMBULTAJE', 'Embultaje'), ('MERMA_EMBULTAJE', 'Merma de embultaje'), ('DESPACHO_MAYORISTA', 'Despacho a mayorista'), ('TRASLADO_PDV', 'Traslado a punto de venta'), ('AJUSTE_CONTEO', 'Ajuste de conteo'), ('INVENTARIO_INICIAL', 'Inventario inicial'), ('CONSUMO_EMBULTAJE', 'Consumo por embultaje'), ('PRODUCCION_EMBULTAJE', 'Producción por embultaje')], max_length=30),
        ),
        migrations.AddConstraint(
            model_name='lote',
            constraint=models.CheckConstraint(condition=models.Q(('origen__in', ['RECEPCION', 'TRANSFORMACION', 'INVENTARIO_INICIAL', 'EMBULTAJE'])), name='lote_origen_valido'),
        ),
        migrations.AddConstraint(
            model_name='lote',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('documento_proveedor_linea__isnull', False), ('lote_origen__isnull', True), ('origen', 'RECEPCION')), models.Q(('documento_proveedor_linea__isnull', True), ('lote_origen__isnull', False), ('origen', 'TRANSFORMACION')), models.Q(('documento_proveedor_linea__isnull', True), ('lote_origen__isnull', True), ('origen', 'INVENTARIO_INICIAL')), models.Q(('documento_proveedor_linea__isnull', True), ('lote_origen__isnull', False), ('origen', 'EMBULTAJE')), _connector='OR'), name='lote_origen_coherente'),
        ),
        migrations.AddConstraint(
            model_name='movimiento',
            constraint=models.CheckConstraint(condition=models.Q(('tipo__in', ['RECEPCION', 'TRASLADO_INTERNO', 'CONSUMO_TRANSFORMACION', 'PRODUCCION_TRANSFORMACION', 'EMBULTAJE', 'MERMA_EMBULTAJE', 'DESPACHO_MAYORISTA', 'TRASLADO_PDV', 'AJUSTE_CONTEO', 'INVENTARIO_INICIAL', 'CONSUMO_EMBULTAJE', 'PRODUCCION_EMBULTAJE'])), name='movimiento_tipo_valido'),
        ),
    ]
