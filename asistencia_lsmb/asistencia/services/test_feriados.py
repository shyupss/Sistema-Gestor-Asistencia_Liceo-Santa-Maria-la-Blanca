from datetime import date

from django.test import SimpleTestCase

from .feriados import FeriadosError, validar_dia_asistencia


class FeriadosServiceTests(SimpleTestCase):
    def test_rechaza_un_feriado_irrenunciable(self):
        with self.assertRaisesRegex(FeriadosError, "irrenunciable"):
            validar_dia_asistencia(date(2026, 9, 18))

    def test_rechaza_todos_los_feriados_irrenunciables_fijos(self):
        for fecha in (
            date(2026, 1, 1),
            date(2026, 5, 1),
            date(2026, 9, 18),
            date(2026, 9, 19),
            date(2026, 12, 25),
        ):
            with self.subTest(fecha=fecha), self.assertRaises(FeriadosError):
                validar_dia_asistencia(fecha)

    def test_permite_feriado_no_irrenunciable_del_20_de_agosto(self):
        validar_dia_asistencia(date(2026, 8, 20))
