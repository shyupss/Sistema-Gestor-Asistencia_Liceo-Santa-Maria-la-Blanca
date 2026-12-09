from django.core.management.base import BaseCommand

from reportes.services.retencion import expirar_archivos_reportes


class Command(BaseCommand):
    help = "Elimina archivos de reportes de más de 365 días y conserva su historial."

    def handle(self, *args, **options):
        expirados = expirar_archivos_reportes()
        self.stdout.write(
            self.style.SUCCESS(
                f"Archivos de reportes expirados: {expirados}."
            )
        )
