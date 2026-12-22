import re
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase

from alertas.management.commands.sembrar_estados import NIVELES
from alertas.models import Estado
from alertas.services.niveles import clasificar_asistencia


def sembrar():
    salida = StringIO()
    call_command("sembrar_estados", stdout=salida)
    return salida.getvalue()


class SembrarEstadosTests(TestCase):
    def test_crea_los_cuatro_niveles_en_bd_vacia(self):
        sembrar()
        datos = {
            e.nombre: (e.umbral_minimo, e.es_no_ideal, e.color)
            for e in Estado.objects.all()
        }
        self.assertEqual(
            datos,
            {
                "Óptimo": (Decimal("95"), False, "verde"),
                "Adecuado": (Decimal("90"), False, "azul"),
                "Atención": (Decimal("85"), True, "amarillo"),
                "Crítico": (Decimal("0"), True, "rojo"),
            },
        )

    def test_es_idempotente(self):
        sembrar()
        salida = sembrar()
        self.assertEqual(Estado.objects.count(), 4)
        self.assertIn("Estados creados: 0", salida)

    def test_con_cualquier_estado_existente_no_crea_ni_modifica_nada(self):
        Estado.objects.create(
            nombre="Personalizado", umbral_minimo=40,
            es_no_ideal=False, color="rojo",
        )
        salida = sembrar()
        self.assertEqual(Estado.objects.count(), 1)
        existente = Estado.objects.get()
        self.assertEqual(existente.nombre, "Personalizado")
        self.assertEqual(existente.umbral_minimo, Decimal("40"))
        self.assertFalse(existente.es_no_ideal)
        self.assertEqual(existente.color, "rojo")
        self.assertIn("Estados creados: 0", salida)


    def test_los_rangos_resultantes_son_los_acordados(self):
        """Óptimo desde 95 %, Adecuado 90-95 %, Atención 85-90 % y Crítico bajo 85 %; el umbral es inclusivo."""
        sembrar()
        estados = list(Estado.objects.all())
        esperado = {
            Decimal("100"): "Óptimo", Decimal("95"): "Óptimo",
            Decimal("94.99"): "Adecuado", Decimal("90"): "Adecuado",
            Decimal("89.99"): "Atención", Decimal("85"): "Atención",
            Decimal("84.99"): "Crítico", Decimal("0"): "Crítico",
        }
        for porcentaje, nombre in esperado.items():
            with self.subTest(porcentaje=porcentaje):
                self.assertEqual(clasificar_asistencia(porcentaje, estados).nombre, nombre)

    def test_coincide_con_los_valores_de_restablecer_del_front(self):
        """«Restablecer» en la pantalla de configuración debe dejar los mismos niveles que esta semilla."""
        js = (Path(__file__).parent / "static" / "alertas" / "js" / "configuracion.js").read_text(encoding="utf-8")
        bloque = re.search(r"const NIVELES_DEFECTO = \[(.*?)\];", js, re.S)
        self.assertIsNotNone(bloque, "no se encontró NIVELES_DEFECTO en configuracion.js")
        encontrados = re.findall(
            r"nombre:\s*'([^']+)',\s*desde:\s*(\d+),\s*color:\s*'([^']+)',\s*emite_alerta:\s*(true|false)",
            bloque.group(1),
        )
        front = {nombre: (Decimal(desde), emite == "true", color) for nombre, desde, color, emite in encontrados}
        semilla = {nombre: (Decimal(umbral), no_ideal, color) for nombre, umbral, no_ideal, color in NIVELES}
        self.assertEqual(len(encontrados), len(NIVELES))
        self.assertEqual(front, semilla)


class ColorEstadoTests(TestCase):
    def _estado(self, color):
        return Estado(nombre="X", umbral_minimo=0, color=color)

    def test_full_clean_rechaza_color_fuera_de_la_lista(self):
        with self.assertRaises(ValidationError) as ctx:
            self._estado("#FF0000").full_clean()
        self.assertIn("color", ctx.exception.message_dict)

    def test_full_clean_acepta_color_valido(self):
        self._estado("verde").full_clean()

    def test_color_por_defecto_es_valido(self):
        self.assertEqual(Estado().color, "gris")
        Estado(nombre="X", umbral_minimo=0).full_clean()
