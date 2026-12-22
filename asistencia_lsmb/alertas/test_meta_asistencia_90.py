"""Migración 0021: la meta de asistencia por defecto pasa de 75 % a 90 %."""
import importlib

from django.apps import apps
from django.test import TestCase

from alertas.models import ConfigGeneral

migracion = importlib.import_module("alertas.migrations.0021_meta_asistencia_90")


class MetaPorDefectoTests(TestCase):
    def test_el_default_del_modelo_es_90(self):
        self.assertEqual(ConfigGeneral._meta.get_field("meta_asistencia").default, 90)

    def test_una_base_nueva_arranca_en_90(self):
        self.assertEqual(ConfigGeneral.objects.get().meta_asistencia, 90)

    def test_una_fila_creada_despues_nace_en_90(self):
        ConfigGeneral.objects.all().delete()
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)


class MigracionMeta90Tests(TestCase):
    def _ejecutar(self):
        migracion.subir_meta(apps, None)

    def test_la_fila_con_el_75_de_fabrica_pasa_a_90(self):
        ConfigGeneral.objects.filter(pk=1).update(meta_asistencia=75)
        self._ejecutar()
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)

    def test_una_meta_configurada_no_se_toca(self):
        for valor in (0, 60, 74, 76, 85, 89, 91, 100):
            with self.subTest(valor=valor):
                ConfigGeneral.objects.filter(pk=1).update(meta_asistencia=valor)
                self._ejecutar()
                self.assertEqual(ConfigGeneral.obtener().meta_asistencia, valor)

    def test_se_puede_ejecutar_dos_veces(self):
        ConfigGeneral.objects.filter(pk=1).update(meta_asistencia=75)
        self._ejecutar()
        self._ejecutar()
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)

    def test_sin_fila_no_falla(self):
        ConfigGeneral.objects.all().delete()
        self._ejecutar()
        self.assertEqual(ConfigGeneral.objects.count(), 0)
