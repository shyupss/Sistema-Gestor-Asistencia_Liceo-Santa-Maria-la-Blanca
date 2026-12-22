"""La meta de asistencia por defecto pasa de 75 % a 90 %.

El campo cambia de valor por defecto (las filas nuevas nacen con 90) y la fila única de `config_general` que
todavía tiene el 75 de fábrica pasa a 90. Una meta distinta de 75, es decir, una que alguien configuró, no se toca.
"""
import django.core.validators
from django.db import migrations, models

META_ANTERIOR = 75
META_NUEVA = 90


def subir_meta(apps, schema_editor):
    ConfigGeneral = apps.get_model('alertas', 'ConfigGeneral')
    ConfigGeneral.objects.filter(meta_asistencia=META_ANTERIOR).update(meta_asistencia=META_NUEVA)


class Migration(migrations.Migration):

    dependencies = [
        ('alertas', '0020_permiso_ver_como_otro_rol'),
    ]

    operations = [
        migrations.AlterField(
            model_name='configgeneral',
            name='meta_asistencia',
            field=models.PositiveSmallIntegerField(
                default=META_NUEVA,
                validators=[
                    django.core.validators.MinValueValidator(0),
                    django.core.validators.MaxValueValidator(100),
                ],
            ),
        ),
        # Al volver atrás el valor no se restaura: no hay forma de saber si el 90 era el de fábrica o uno configurado.
        migrations.RunPython(subir_meta, migrations.RunPython.noop),
    ]
