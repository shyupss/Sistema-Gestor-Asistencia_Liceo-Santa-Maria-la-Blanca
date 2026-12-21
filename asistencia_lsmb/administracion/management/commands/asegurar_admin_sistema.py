from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from administracion.services.admin_sistema import AdminSistemaError, asegurar_admin_sistema


class Command(BaseCommand):
    help = (
        "Deja lista la cuenta de administración del sistema (ADMIN_SISTEMA_EMAIL, por defecto asistencia@lsmb.cl): "
        "funcionario y cuenta activos, con el rol 'Administrador del sistema' y todos los permisos. Es idempotente y "
        "repara lo que alguien haya desactivado o quitado. Corre solo al iniciar el contenedor."
    )

    def handle(self, *args, **options):
        try:
            resultado = asegurar_admin_sistema(settings.ADMIN_SISTEMA_EMAIL)
        except AdminSistemaError as exc:
            raise CommandError(str(exc))
        if resultado.cambios:
            self.stdout.write(self.style.SUCCESS(f"Cuenta de administración {resultado.email}: " + "; ".join(resultado.cambios)))
        else:
            self.stdout.write(f"Cuenta de administración {resultado.email}: ya estaba lista.")
