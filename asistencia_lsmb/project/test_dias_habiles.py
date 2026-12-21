import datetime

from django.test import SimpleTestCase

from project.dias_habiles import es_dia_habil


class DiasHabilesTests(SimpleTestCase):
    def test_de_lunes_a_viernes_son_habiles(self):
        for dia in range(14, 19):  # diciembre de 2026
            with self.subTest(dia=dia):
                self.assertTrue(es_dia_habil(datetime.date(2026, 12, dia)))

    def test_el_fin_de_semana_no(self):
        self.assertFalse(es_dia_habil(datetime.date(2026, 12, 19)))
        self.assertFalse(es_dia_habil(datetime.date(2026, 12, 20)))

    def test_los_feriados_irrenunciables_no(self):
        for fecha in (
            datetime.date(2026, 1, 1), datetime.date(2026, 5, 1), datetime.date(2026, 9, 18),
            datetime.date(2026, 9, 19), datetime.date(2026, 12, 25),
        ):
            with self.subTest(fecha=fecha):
                self.assertFalse(es_dia_habil(fecha))

    def test_se_usa_para_el_envio_de_alertas(self):
        from django.conf import settings
        self.assertEqual(settings.ALERTAS_ES_DIA_HABIL, "project.dias_habiles.es_dia_habil")
