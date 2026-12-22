from django.db import migrations


def crear_permiso(apps, schema_editor):
    """Idempotente: permiso 'ver_como_otro_rol' (usar «Ver como»: ver el sistema como lo vería otro rol).

    No se asigna a ningún rol aquí: la cuenta de administración del sistema lo recibe al arrancar
    (asegurar_admin_sistema le da todos los permisos que existan). Quien quiera darlo a otro rol lo hace desde el admin.
    """
    Permiso = apps.get_model('alertas', 'Permiso')
    Permiso.objects.update_or_create(
        codigo='ver_como_otro_rol',
        defaults={
            'nombre': 'Ver como otro rol',
            'descripcion': (
                'Permite ver el sistema como lo vería otro rol (y, si ve cursos seleccionados, los cursos que se '
                'elijan) para probar las vistas. Es solo lectura, pero muestra todo lo que ve cualquier rol: '
                'conviene darlo solo a la administración.'
            ),
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ('alertas', '0019_cargo_valores_iniciales'),
    ]

    operations = [
        migrations.RunPython(crear_permiso, migrations.RunPython.noop),
    ]
