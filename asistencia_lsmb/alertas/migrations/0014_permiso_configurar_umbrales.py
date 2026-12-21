from django.db import migrations


def crear_permiso(apps, schema_editor):
    """Idempotente: permiso 'configurar_umbrales' (ver y cambiar la configuración de alertas)."""
    Permiso = apps.get_model('alertas', 'Permiso')
    Permiso.objects.get_or_create(
        codigo='configurar_umbrales',
        defaults={
            'nombre': 'Configurar umbrales',
            'descripcion': (
                'Permite ver y cambiar la configuración de alertas: niveles, umbrales, '
                'a quién se notifica y cuándo se envían los resúmenes.'
            ),
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ('alertas', '0013_funcionario_alertas_vistas_hasta'),
    ]

    operations = [
        migrations.RunPython(crear_permiso, migrations.RunPython.noop),
    ]
