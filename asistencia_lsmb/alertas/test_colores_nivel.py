"""Clases de Tailwind de la tarjeta del listado."""
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from alertas.models import Estado
from alertas.services.colores_nivel import FAMILIAS_CON_TONOS, clases_tarjeta

CLAVES = {"borde", "icono_fondo", "icono", "insignia_fondo", "insignia_texto"}


class ClasesTarjetaTests(SimpleTestCase):
    def test_una_familia_con_tonos_usa_los_de_su_color(self):
        self.assertEqual(clases_tarjeta("rojo"), {
            "borde": "border-l-rojo", "icono_fondo": "bg-rojo-claro", "icono": "text-rojo",
            "insignia_fondo": "bg-rojo-fondo", "insignia_texto": "text-rojo-oscuro",
        })

    def test_todas_las_familias_con_tonos_traen_las_cinco_clases_con_su_nombre(self):
        for color in FAMILIAS_CON_TONOS:
            with self.subTest(color=color):
                clases = clases_tarjeta(color)
                self.assertEqual(set(clases), CLAVES)
                self.assertTrue(all(color in clase for clase in clases.values()))

    def test_el_gris_y_un_color_desconocido_usan_un_gris_legible(self):
        for color in ("gris", "fucsia", "", None):
            with self.subTest(color=color):
                clases = clases_tarjeta(color)
                self.assertEqual(set(clases), CLAVES)
                self.assertEqual(clases["borde"], "border-l-gris-texto")
                self.assertEqual(clases["insignia_fondo"], "bg-gris-claro")
                self.assertEqual(clases["insignia_texto"], "text-negro-texto")

    def test_todos_los_colores_de_estado_estan_cubiertos(self):
        for color, _ in Estado.COLORES:
            with self.subTest(color=color):
                self.assertEqual(set(clases_tarjeta(color)), CLAVES)

    def test_las_clases_del_gris_existen_en_la_paleta(self):
        paleta = Path(settings.BASE_DIR, "static", "js", "tailwind.config.js").read_text(encoding="utf-8")
        # Los tonos que usa el gris de repuesto deben estar definidos: gris.texto, gris.claro y negro.texto.
        for familia, tono in (("gris", "texto"), ("gris", "claro"), ("negro", "texto")):
            with self.subTest(familia=familia, tono=tono):
                bloque = re.search(rf"\b{familia}:\s*{{([^}}]*)}}", paleta)
                self.assertIsNotNone(bloque)
                self.assertRegex(bloque.group(1), rf"\b{tono}:")
