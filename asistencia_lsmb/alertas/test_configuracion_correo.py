"""Configuración del correo saliente: EMAIL_TIMEOUT.

Sin un tiempo máximo, un servidor SMTP lento deja colgado al worker de Celery que envía los resúmenes.
Django ya pasa EMAIL_TIMEOUT al abrir la conexión SMTP; aquí se prueba que la configuración lo define
(con su valor por defecto y su validación) y que el envío normal lo respeta.
"""
import importlib.util
import os
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.mail import EmailMultiAlternatives, get_connection
from django.core.mail.backends.smtp import EmailBackend
from django.test import SimpleTestCase, override_settings

SMTP = "django.core.mail.backends.smtp.EmailBackend"


def cargar_settings(**entorno):
    """Ejecuta una copia de project/settings.py con ese entorno (sin leer el .env real) y devuelve el módulo."""
    ruta = Path(settings.BASE_DIR) / "project" / "settings.py"
    spec = importlib.util.spec_from_file_location("settings_de_prueba", ruta)
    modulo = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, entorno), mock.patch("dotenv.load_dotenv"):
        spec.loader.exec_module(modulo)
    return modulo


class LecturaDelEntornoTests(SimpleTestCase):
    def test_vacio_usa_20_segundos(self):
        self.assertEqual(cargar_settings(EMAIL_TIMEOUT="").EMAIL_TIMEOUT, 20)

    def test_espacios_cuentan_como_vacio(self):
        self.assertEqual(cargar_settings(EMAIL_TIMEOUT="   ").EMAIL_TIMEOUT, 20)

    def test_toma_el_valor_del_entorno(self):
        self.assertEqual(cargar_settings(EMAIL_TIMEOUT="45").EMAIL_TIMEOUT, 45)
        self.assertEqual(cargar_settings(EMAIL_TIMEOUT=" 5 ").EMAIL_TIMEOUT, 5)

    def test_cero_y_negativos_se_rechazan(self):
        # Con 0 el socket queda sin bloqueo y toda conexión falla: mejor que el arranque lo diga.
        for valor in ("0", "-5"):
            with self.subTest(valor=valor), self.assertRaises(ImproperlyConfigured):
                cargar_settings(EMAIL_TIMEOUT=valor)

    def test_texto_no_numerico_falla_al_arrancar(self):
        with self.assertRaises(ValueError):
            cargar_settings(EMAIL_TIMEOUT="rapido")

    def test_la_configuracion_en_uso_tiene_un_limite_positivo(self):
        self.assertIsInstance(settings.EMAIL_TIMEOUT, int)
        self.assertGreater(settings.EMAIL_TIMEOUT, 0)


class EnvioSmtpTests(SimpleTestCase):
    @override_settings(EMAIL_TIMEOUT=7)
    def test_la_conexion_smtp_toma_el_limite_de_la_configuracion(self):
        self.assertEqual(get_connection(SMTP).timeout, 7)

    @override_settings(
        EMAIL_BACKEND=SMTP, EMAIL_HOST="smtp.prueba", EMAIL_PORT=587, EMAIL_USE_TLS=False,
        EMAIL_HOST_USER="", EMAIL_HOST_PASSWORD="", EMAIL_TIMEOUT=7,
    )
    def test_el_envio_normal_abre_el_socket_con_ese_limite(self):
        """Mismo camino que alertas.services.envio_alertas.enviar_resumen: mensaje.send() sin conexión propia."""
        with mock.patch.object(EmailBackend, "connection_class", new=mock.MagicMock()) as conexion:
            EmailMultiAlternatives("Asunto", "Texto", "asistencia@lsmb.cl", ["destino@lsmb.cl"]).send(
                fail_silently=False
            )
        conexion.assert_called_once()
        self.assertEqual(conexion.call_args.kwargs.get("timeout"), 7)
