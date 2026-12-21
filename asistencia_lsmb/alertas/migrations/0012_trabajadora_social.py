import re

from django.db import migrations

ANTES = "Asistente social"
AHORA = "Trabajadora social"
SLUG_ANTES = "asistentesocial"
SLUG_AHORA = "trabajadorasocial"


def _renombrar_cargo_o_rol(modelo, viejo, nuevo):
    """Renombra el registro que se llama `viejo` (sin distinguir mayúsculas), salvo que ya exista `nuevo`."""
    if modelo.objects.filter(nombre__iexact=nuevo).exists():
        return
    modelo.objects.filter(nombre__iexact=viejo).update(nombre=nuevo)


def _renombrar_funcionarios_de_prueba(Funcionario, viejo, nuevo, slug_viejo, slug_nuevo):
    """Funcionarios del ambiente de prueba: "<viejo> Prueba N" y usuario+<slug_viejo>N@dominio.

    Solo se tocan los que siguen ese patron exacto, y el correo solo si el nuevo no lo usa otro.
    Sin esto, "Preparar ambiente de prueba" chocaria por el RUT de esos funcionarios.
    """
    patron_correo = re.compile(rf"^(?P<usuario>[^+]+)\+{slug_viejo}(?P<numero>\d+)@(?P<dominio>.+)$", re.IGNORECASE)
    for funcionario in Funcionario.objects.filter(nombre__startswith=f"{viejo} Prueba "):
        cambios = {"nombre": f"{nuevo} Prueba " + funcionario.nombre[len(f"{viejo} Prueba "):]}
        coincide = patron_correo.match(funcionario.email)
        if coincide:
            correo = f"{coincide['usuario']}+{slug_nuevo}{coincide['numero']}@{coincide['dominio']}"
            if not Funcionario.objects.filter(email__iexact=correo).exists():
                cambios["email"] = correo
        Funcionario.objects.filter(pk=funcionario.pk).update(**cambios)


def _renombrar(apps, viejo, nuevo, slug_viejo, slug_nuevo):
    _renombrar_cargo_o_rol(apps.get_model("alertas", "Rol"), viejo, nuevo)
    _renombrar_cargo_o_rol(apps.get_model("alertas", "Cargo"), viejo, nuevo)
    _renombrar_funcionarios_de_prueba(apps.get_model("alertas", "Funcionario"), viejo, nuevo, slug_viejo, slug_nuevo)


def a_trabajadora_social(apps, schema_editor):
    """Asistente social pasa a llamarse Trabajadora social (acuerdo de una reunion del proyecto).

    Renombra el rol y el cargo, y los funcionarios del ambiente de prueba. Las BD que no
    tienen esos registros (la de produccion, por ejemplo) quedan igual.
    """
    _renombrar(apps, ANTES, AHORA, SLUG_ANTES, SLUG_AHORA)


def a_asistente_social(apps, schema_editor):
    _renombrar(apps, AHORA, ANTES, SLUG_AHORA, SLUG_ANTES)


class Migration(migrations.Migration):

    dependencies = [
        ('alertas', '0011_envio_programado'),
    ]

    operations = [
        migrations.RunPython(a_trabajadora_social, a_asistente_social),
    ]
