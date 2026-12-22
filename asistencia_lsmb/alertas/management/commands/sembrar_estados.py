from django.core.management.base import BaseCommand

from alertas.models import Estado

# Cada nivel va desde su umbral_minimo (inclusive) hasta el umbral del nivel siguiente.
# Deben coincidir con NIVELES_DEFECTO de alertas/static/alertas/js/configuracion.js (botón «Restablecer»);
# alertas/tests.py lo comprueba.
NIVELES = [
    # nombre, umbral_minimo, es_no_ideal, color (familia de Tailwind)
    ("Óptimo", 95, False, "verde"),      # 95 % o más
    ("Adecuado", 90, False, "azul"),     # desde 90 % y menos de 95 %
    ("Atención", 85, True, "amarillo"),  # desde 85 % y menos de 90 %
    ("Crítico", 0, True, "rojo"),        # menos de 85 %
]


class Command(BaseCommand):
    help = (
        "Crea los 4 niveles de Estado por defecto solo si la tabla Estado está vacía. "
        "Si existe al menos un Estado, no crea ni modifica nada."
    )

    def handle(self, *args, **options):
        if Estado.objects.exists():
            self.stdout.write(
                "Ya existen estados: no se crea ni modifica nada. Estados creados: 0"
            )
            return

        for nombre, umbral, es_no_ideal, color in NIVELES:
            Estado.objects.create(
                nombre=nombre,
                umbral_minimo=umbral,
                es_no_ideal=es_no_ideal,
                color=color,
            )
        self.stdout.write(f"Estados creados: {len(NIVELES)}")
