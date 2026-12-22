from django.db import migrations

# Cargo -> rol que `crear_accesos` les dio al cargarlos. Se usa solo para completar los cargos que ya existen, y solo
# si el cargo y el rol existen y el cargo todavía no tiene rol por defecto.
ROL_POR_CARGO = {
    'Profesor': 'Profesor',
    'Inspector': 'Inspector',
    'Inspector general': 'Inspector general',
    'Trabajadora social': 'Trabajadora social',
    'Director': 'Rector',
    'Informático': 'Administrador',
    'Administrador del sistema': 'Administrador del sistema',
    'Sin función': 'Funcionario',
}
# Cargos que pueden ser profesor jefe: hasta ahora el formulario de curso solo ofrecía el cargo "Profesor".
CARGOS_PROFESOR_JEFE = ('Profesor',)


def completar_cargos(apps, schema_editor):
    """Idempotente: no pisa lo que ya tenga un valor."""
    Cargo = apps.get_model('alertas', 'Cargo')
    Rol = apps.get_model('alertas', 'Rol')
    for nombre in CARGOS_PROFESOR_JEFE:
        Cargo.objects.filter(nombre__iexact=nombre).update(puede_ser_profesor_jefe=True)
    for nombre_cargo, nombre_rol in ROL_POR_CARGO.items():
        rol = Rol.objects.filter(nombre__iexact=nombre_rol).first()
        if rol is not None:
            Cargo.objects.filter(nombre__iexact=nombre_cargo, rol_por_defecto__isnull=True).update(rol_por_defecto=rol)


class Migration(migrations.Migration):

    dependencies = [
        ('alertas', '0018_cargo_rol_por_defecto_y_profesor_jefe'),
    ]

    operations = [
        migrations.RunPython(completar_cargos, migrations.RunPython.noop),
    ]
