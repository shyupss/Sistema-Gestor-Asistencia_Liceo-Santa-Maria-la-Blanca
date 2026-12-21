"""ultimo_envio_programado: la función pura que dice cuándo le tocó el último envío a una configuración."""
import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from alertas.models import ConfigGeneral
from alertas.services.programacion_envio import dia_de_semana, ultimo_envio_programado

CHILE = ZoneInfo("America/Santiago")
HORA = datetime.time(16, 0)


def chile(anio, mes, dia, hora=16, minuto=0):
    return datetime.datetime(anio, mes, dia, hora, minuto, tzinfo=CHILE)


def config(modo, dia_semana=5, dia_mes=1, activa=True, hora=HORA):
    return SimpleNamespace(
        activa=activa, modo=modo, dia_semana_envio=dia_semana, dia_mes_envio=dia_mes, hora_envio=hora,
    )


def sin(*fechas):
    """Calendario de lunes a viernes sin estas fechas (mes, día)."""
    return lambda fecha: fecha.weekday() < 5 and (fecha.month, fecha.day) not in fechas


# Diciembre de 2026: viernes 4, 11, 18 y 25; lunes 14, 21 y 28.
class DiarioTests(SimpleTestCase):
    def setUp(self):
        self.config = config("diario")

    def test_pasada_la_hora_es_el_de_hoy(self):
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 17, 16, 30)), chile(2026, 12, 17))

    def test_a_la_hora_exacta_ya_cuenta(self):
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 17)), chile(2026, 12, 17))

    def test_antes_de_la_hora_es_el_del_dia_habil_anterior(self):
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 17, 15, 59)), chile(2026, 12, 16))

    def test_el_fin_de_semana_y_el_lunes_temprano_dan_el_viernes(self):
        for ahora in (chile(2026, 12, 19, 12), chile(2026, 12, 20, 23), chile(2026, 12, 21, 9)):
            with self.subTest(ahora=ahora):
                self.assertEqual(ultimo_envio_programado(self.config, ahora), chile(2026, 12, 18))

    def test_un_dia_no_habil_se_salta_y_no_se_pospone(self):
        es_habil = sin((12, 23))
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 23, 17), es_habil), chile(2026, 12, 22))
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 24, 15), es_habil), chile(2026, 12, 22))
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 24, 17), es_habil), chile(2026, 12, 24))


class SemanalTests(SimpleTestCase):
    def setUp(self):
        self.config = config("semanal", dia_semana=5)  # viernes

    def test_antes_y_despues_de_la_hora_del_viernes(self):
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 18, 15, 59)), chile(2026, 12, 11))
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 18)), chile(2026, 12, 18))

    def test_el_resto_de_la_semana_sigue_siendo_el_viernes(self):
        for ahora in (chile(2026, 12, 19, 10), chile(2026, 12, 21, 10), chile(2026, 12, 24, 23)):
            with self.subTest(ahora=ahora):
                self.assertEqual(ultimo_envio_programado(self.config, ahora), chile(2026, 12, 18))

    def test_si_el_viernes_no_es_habil_pasa_al_lunes(self):
        es_habil = sin((12, 25))
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 25, 17), es_habil), chile(2026, 12, 18))
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 28, 15, 59), es_habil), chile(2026, 12, 18))
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 28), es_habil), chile(2026, 12, 28))

    def test_si_tampoco_lo_es_el_lunes_pasa_al_martes(self):
        es_habil = sin((12, 25), (12, 28))
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 28, 17), es_habil), chile(2026, 12, 18))
        self.assertEqual(ultimo_envio_programado(self.config, chile(2026, 12, 29), es_habil), chile(2026, 12, 29))

    def test_un_dia_de_fin_de_semana_siempre_pasa_al_lunes(self):
        sabado = config("semanal", dia_semana=6)
        self.assertEqual(ultimo_envio_programado(sabado, chile(2026, 12, 19, 17)), chile(2026, 12, 14))
        self.assertEqual(ultimo_envio_programado(sabado, chile(2026, 12, 21, 15, 59)), chile(2026, 12, 14))
        self.assertEqual(ultimo_envio_programado(sabado, chile(2026, 12, 21)), chile(2026, 12, 21))

    def test_lunes_y_domingo_son_los_extremos_de_la_semana(self):
        lunes = config("semanal", dia_semana=1)
        domingo = config("semanal", dia_semana=7)
        self.assertEqual(ultimo_envio_programado(lunes, chile(2026, 12, 20)), chile(2026, 12, 14))
        # El domingo no es hábil: el envío de cada semana pasa al lunes siguiente.
        self.assertEqual(ultimo_envio_programado(domingo, chile(2026, 12, 20, 17)), chile(2026, 12, 14))
        self.assertEqual(ultimo_envio_programado(domingo, chile(2026, 12, 21, 15, 59)), chile(2026, 12, 14))
        self.assertEqual(ultimo_envio_programado(domingo, chile(2026, 12, 21)), chile(2026, 12, 21))


class MensualTests(SimpleTestCase):
    def test_el_dia_del_mes_pasada_la_hora(self):
        mensual = config("mensual", dia_mes=15)
        self.assertEqual(ultimo_envio_programado(mensual, chile(2026, 12, 15, 15, 59)), chile(2026, 11, 16))
        self.assertEqual(ultimo_envio_programado(mensual, chile(2026, 12, 15)), chile(2026, 12, 15))

    def test_un_dia_que_cae_en_fin_de_semana_pasa_al_lunes(self):
        # El 15 de noviembre de 2026 es domingo.
        self.assertEqual(ultimo_envio_programado(config("mensual", dia_mes=15), chile(2026, 11, 20)), chile(2026, 11, 16))

    def test_si_el_mes_no_tiene_ese_dia_se_usa_el_ultimo(self):
        treinta_y_uno = config("mensual", dia_mes=31)
        self.assertEqual(ultimo_envio_programado(treinta_y_uno, chile(2026, 11, 30)), chile(2026, 11, 30))
        self.assertEqual(ultimo_envio_programado(treinta_y_uno, chile(2026, 12, 1, 10)), chile(2026, 11, 30))
        self.assertEqual(ultimo_envio_programado(treinta_y_uno, chile(2024, 2, 29)), chile(2024, 2, 29))

    def test_el_envio_pospuesto_puede_caer_en_el_mes_siguiente(self):
        treinta_y_uno = config("mensual", dia_mes=31)
        # 31-ene-2026 y 28-feb-2026 son sábado: pasan al lunes 2-feb y al lunes 2-mar.
        self.assertEqual(ultimo_envio_programado(treinta_y_uno, chile(2026, 2, 28, 20)), chile(2026, 2, 2))
        self.assertEqual(ultimo_envio_programado(treinta_y_uno, chile(2026, 3, 2, 15, 59)), chile(2026, 2, 2))
        self.assertEqual(ultimo_envio_programado(treinta_y_uno, chile(2026, 3, 2)), chile(2026, 3, 2))

    def test_cruza_el_cambio_de_anio(self):
        self.assertEqual(ultimo_envio_programado(config("mensual", dia_mes=31), chile(2026, 1, 5)), chile(2025, 12, 31))

    def test_primer_dia_con_feriado_pasa_al_siguiente_habil(self):
        mensual = config("mensual", dia_mes=1)
        es_habil = sin((5, 1))
        self.assertEqual(ultimo_envio_programado(mensual, chile(2026, 5, 1, 17), es_habil), chile(2026, 4, 1))
        self.assertEqual(ultimo_envio_programado(mensual, chile(2026, 5, 4), es_habil), chile(2026, 5, 4))


class GeneralTests(SimpleTestCase):
    def test_inactiva_no_programa_nada(self):
        for modo in ("diario", "semanal", "mensual"):
            with self.subTest(modo=modo):
                self.assertIsNone(ultimo_envio_programado(config(modo, activa=False), chile(2026, 12, 18, 17)))

    def test_la_hora_es_la_de_chile_aunque_ahora_venga_en_utc(self):
        utc = datetime.datetime(2026, 12, 17, 19, 30, tzinfo=datetime.timezone.utc)  # 16:30 en Chile
        self.assertEqual(ultimo_envio_programado(config("diario"), utc), chile(2026, 12, 17))

    def test_en_invierno_sigue_siendo_las_4_de_la_tarde_de_chile(self):
        momento = ultimo_envio_programado(config("diario"), chile(2026, 7, 17, 18))
        self.assertEqual(momento, chile(2026, 7, 17))
        self.assertEqual(momento.utcoffset(), datetime.timedelta(hours=-4))

    def test_la_configuracion_de_fabrica_es_el_viernes_a_las_4(self):
        self.assertEqual(ultimo_envio_programado(ConfigGeneral(), chile(2026, 12, 18, 16, 1)), chile(2026, 12, 18))

    def test_sin_dias_habiles_devuelve_none(self):
        for modo in ("diario", "semanal", "mensual"):
            with self.subTest(modo=modo):
                self.assertIsNone(ultimo_envio_programado(config(modo), chile(2026, 12, 18, 17), lambda fecha: False))

    def test_exige_hora_con_zona_horaria(self):
        with self.assertRaises(ValueError):
            ultimo_envio_programado(config("diario"), datetime.datetime(2026, 12, 18, 17))

    def test_modo_desconocido(self):
        with self.assertRaises(ValueError):
            ultimo_envio_programado(config("quincenal"), chile(2026, 12, 18, 17))

    def test_por_omision_los_habiles_son_de_lunes_a_viernes(self):
        self.assertTrue(dia_de_semana(datetime.date(2026, 12, 18)))
        self.assertFalse(dia_de_semana(datetime.date(2026, 12, 19)))
        self.assertFalse(dia_de_semana(datetime.date(2026, 12, 20)))
