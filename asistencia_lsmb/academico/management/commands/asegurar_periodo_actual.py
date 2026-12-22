"""Deja creado el período académico del año actual con sus 12 cursos base.

Es idempotente y solo crea: si el período del año ya existe no lo toca, así que un curso que alguien haya
quitado no se vuelve a crear en cada despliegue.
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from academico.services.periodos import asegurar_periodo


class Command(BaseCommand):
    help = "Crea el período académico del año actual con los cursos base (I a IV medio, A a C) si no existe."

    def handle(self, *args, **options):
        anio = timezone.localdate().year
        periodo, creado = asegurar_periodo(anio)
        if creado:
            self.stdout.write(self.style.SUCCESS(
                f"Período {periodo.anio} creado con {periodo.cursos.count()} cursos."
            ))
        else:
            self.stdout.write(f"El período {periodo.anio} ya existe: no se modificó.")
