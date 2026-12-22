from django.db import migrations


def crear_permiso(apps, schema_editor):
    """Idempotente: permiso 'gestionar_accesos' (crear roles y cuentas de acceso desde Administración).

    No se asigna a ningún rol aquí: la cuenta de administración del sistema lo recibe al arrancar
    (asegurar_admin_sistema le da todos los permisos que existan). Quien quiera darlo a otro rol lo hace desde
    Administración → Accesos.
    """
    Permiso = apps.get_model('alertas', 'Permiso')
    Permiso.objects.update_or_create(
        codigo='gestionar_accesos',
        defaults={
            'nombre': 'Gestionar accesos',
            'descripcion': (
                'Permite crear y editar roles (con sus permisos, alcance y avisos por correo) y crear cuentas de '
                'acceso para los funcionarios o cambiarles el rol. Quien lo tiene puede darse permisos a sí mismo a '
                'través de un rol: conviene darlo solo a la administración.'
            ),
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ('alertas', '0021_meta_asistencia_90'),
    ]

    operations = [
        migrations.RunPython(crear_permiso, migrations.RunPython.noop),
    ]
