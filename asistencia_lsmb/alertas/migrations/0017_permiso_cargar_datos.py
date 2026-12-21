from django.db import migrations


def crear_permiso(apps, schema_editor):
    """Idempotente: permiso 'cargar_datos' (usar el módulo de Administración).

    Si la base lo tenía como permiso ficticio (ambiente de prueba), se actualiza su texto: desde ahora
    tiene efecto en el código.
    """
    Permiso = apps.get_model('alertas', 'Permiso')
    Permiso.objects.update_or_create(
        codigo='cargar_datos',
        defaults={
            'nombre': 'Cargar datos',
            'descripcion': (
                'Permite usar el módulo de Administración: cargar planillas, matricular, '
                'eliminar alumnos y gestionar cursos, funcionarios, cargos y períodos.'
            ),
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ('alertas', '0016_merge_login_y_umbrales'),
    ]

    operations = [
        migrations.RunPython(crear_permiso, migrations.RunPython.noop),
    ]
