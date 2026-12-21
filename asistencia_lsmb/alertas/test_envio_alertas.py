"""Envío del correo de alertas: renderizar_correo, enviar_resumen y enviar_resumenes.

Backend de correo en memoria (el de los tests de Django) o BackendQueFalla.
Roles, estados y cursos con nombres arbitrarios.
"""
import datetime
import importlib
import logging
import re
import smtplib
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.core import mail
from django.core.mail.backends import locmem
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch
from django.utils import timezone

from alertas.models import Alerta, Funcionario, Notificacion, NotificacionCurso, Rol
from alertas.test_resumen_alertas import ResumenBase

LOGGER = "alertas.services.envio_alertas"
SITIO = "https://asistencia.example.cl/"
REMITENTE = "alertas@example.cl"
CLAVE = "clave-secreta-de-prueba"


def _envio():
    return importlib.import_module("alertas.services.envio_alertas")


def _resumen(funcionario, **kwargs):
    return importlib.import_module("alertas.services.resumen_alertas").construir_resumen(
        funcionario, **kwargs,
    )


class BackendQueFalla(locmem.EmailBackend):
    """Falla con los correos de `fallan`; los demás llegan a mail.outbox."""

    fallan = set()

    def send_messages(self, messages):
        if any(set(mensaje.to) & self.fallan for mensaje in messages):
            raise smtplib.SMTPException("falla simulada del servidor")
        return super().send_messages(messages)


@override_settings(
    SITE_BASE_URL=SITIO, DEFAULT_FROM_EMAIL=REMITENTE, EMAIL_HOST_PASSWORD=CLAVE,
    NOTIFICACIONES_MODO_PRUEBA=False, NOTIFICACIONES_DESTINO_PRUEBA="",
)
class EnvioBase(ResumenBase):
    """Ana ve 9 alumnos en 2 cursos; Otro no tiene contenido. Sin métodos de test."""

    def setUp(self):
        super().setUp()
        self.ana = self._funcionario(self._rol("Rol general", recibe_todos=True), nombre="Ana Funcionaria")
        self.otro = self._funcionario(
            self._rol("Rol asignado", estados=[self.leve, self.grave]), nombre="Otro Funcionario",
        )
        self.beto = self._caso(self.c1a, self.grave, Decimal("40.50"), "Beto")
        self.carla = self._caso(self.c1a, self.leve, None, "Carla")
        for indice in range(7):
            self._caso(self.c2a, self.leve, 50 + indice, f"Alumno {indice + 1}")
        BackendQueFalla.fallan = set()

    def _fecha(self):
        return self.hoy.strftime("%d/%m/%Y")


class RenderizarCorreoTests(EnvioBase):
    def test_asunto_en_plural_sin_nombres_ni_saltos_de_linea(self):
        asunto = _envio().renderizar_correo(_resumen(self.ana)).asunto
        self.assertEqual(asunto, "Alertas de asistencia: 9 alumnos en 2 cursos")
        self.assertNotRegex(asunto, r"[\r\n]")
        self.assertNotIn("Beto", asunto)

    def test_asunto_en_singular(self):
        solo_grave = self._funcionario(self._rol("Rol grave", Rol.ALCANCE_TODOS, estados=[self.grave]))
        asunto = _envio().renderizar_correo(_resumen(solo_grave)).asunto
        self.assertEqual(asunto, "Alertas de asistencia: 1 alumno en 1 curso")

    def test_texto_y_html_tienen_todo_el_contenido(self):
        correo = _envio().renderizar_correo(_resumen(self.ana))
        for formato, cuerpo in (("texto", correo.texto), ("html", correo.html)):
            with self.subTest(formato=formato):
                for esperado in (
                    "Ana Funcionaria", "9 alumnos", "2 cursos",
                    "I°A", "II°A", "7 alumnos",
                    "Beto", "Grave", "Crítico", "40,5 %",
                    "Carla", "Leve", "Atención", "sin datos",
                    "Alumno 5", "y 2 más", self._fecha(),
                    "https://asistencia.example.cl/alertas/",
                ):
                    self.assertIn(esperado, cuerpo)
                # Solo se listan los primeros ALUMNOS_POR_CURSO.
                self.assertNotIn("Alumno 6", cuerpo)
                self.assertNotIn("None", cuerpo)

    def test_html_autocontenido_con_estilos_en_linea(self):
        html = _envio().renderizar_correo(_resumen(self.ana)).html
        self.assertIn('href="https://asistencia.example.cl/alertas/"', html)
        self.assertIn('style="', html)
        for prohibido in ("<img", "<link", "<style", "<script", "url("):
            with self.subTest(prohibido=prohibido):
                self.assertNotIn(prohibido, html.lower())

    def test_sin_site_base_url_no_hay_link_ni_texto_roto(self):
        with self.settings(SITE_BASE_URL=""):
            correo = _envio().renderizar_correo(_resumen(self.ana))
        for formato, cuerpo in (("texto", correo.texto), ("html", correo.html)):
            with self.subTest(formato=formato):
                self.assertNotIn("http", cuerpo)
                self.assertNotIn("href", cuerpo)
                self.assertNotIn("revisarlas", cuerpo)
                self.assertNotIn("None", cuerpo)

    def test_sin_url_con_nombre_el_link_es_la_raiz(self):
        with mock.patch.object(_envio(), "reverse", side_effect=NoReverseMatch):
            correo = _envio().renderizar_correo(_resumen(self.ana))
        self.assertIn("https://asistencia.example.cl/\n", correo.texto + "\n")
        self.assertIn('href="https://asistencia.example.cl/"', correo.html)

    def test_nombres_con_html_quedan_escapados_en_html_y_sin_escapar_en_texto(self):
        malicioso = "<script>alert(1)</script> & Cía"
        alerta = self._caso(self.c1b, self.grave, 10, malicioso)
        self.ana.nombre = "Ana & <b>Co</b>"
        correo = _envio().renderizar_correo(_resumen(self.ana))
        self.assertIn(malicioso, correo.texto)
        self.assertIn("Ana & <b>Co</b>", correo.texto)
        self.assertNotIn("&lt;", correo.texto)
        self.assertNotIn("&amp;", correo.texto)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; Cía", correo.html)
        self.assertIn("Ana &amp; &lt;b&gt;Co&lt;/b&gt;", correo.html)
        self.assertNotIn("<script", correo.html)
        self.assertNotIn("<b>Co", correo.html)
        self.assertTrue(alerta.pk)


class DisenoCorreoTests(EnvioBase):
    """El correo sigue el diseño del sistema (paleta, tipografías, esquinas) y el link va antes de los cursos."""

    def _correo(self):
        return _envio().renderizar_correo(_resumen(self.ana))

    def test_el_link_va_antes_del_primer_curso_y_una_sola_vez(self):
        correo = self._correo()
        enlace = "https://asistencia.example.cl/alertas/"
        self.assertLess(correo.texto.index(enlace), correo.texto.index("I°A"))
        self.assertLess(correo.html.index(f'href="{enlace}"'), correo.html.index("I°A"))
        self.assertEqual(correo.texto.count(enlace), 1)
        self.assertEqual(correo.html.count(enlace), 1)

    def test_cada_estado_usa_los_tonos_de_su_color(self):
        self.grave.color, self.leve.color = "rojo", "amarillo"
        self.grave.save()
        self.leve.save()
        html = self._correo().html
        for hexadecimal in ("#D9453D", "#FFDCDA", "#791F1F", "#E3A72E", "#FFF2D8", "#7A540F"):
            with self.subTest(hexadecimal=hexadecimal):
                self.assertIn(hexadecimal, html)

    def test_un_color_desconocido_usa_gris(self):
        colores = importlib.import_module("alertas.services.colores_nivel")
        self.assertEqual(colores.tonos_correo("fucsia"), colores.TONOS_CORREO_GRIS)
        self.assertEqual(colores.tonos_correo("gris"), colores.TONOS_CORREO_GRIS)
        self.assertEqual(colores.tonos_correo("rojo")["fondo"], "#FFDCDA")

    def test_los_tonos_coinciden_con_la_paleta_de_tailwind(self):
        colores = importlib.import_module("alertas.services.colores_nivel")
        ruta = Path(__file__).resolve().parent.parent / "static" / "js" / "tailwind.config.js"
        paleta = ruta.read_text(encoding="utf-8")
        self.assertEqual(set(colores.TONOS_CORREO), set(colores.FAMILIAS_CON_TONOS))
        claves = {"borde": "DEFAULT", "fondo": "fondo", "texto": "oscuro", "claro": "claro"}
        for familia, tonos in colores.TONOS_CORREO.items():
            bloque = re.search(rf"\b{familia}:\s*\{{([^}}]*)\}}", paleta).group(1)
            for tono, clave in claves.items():
                valor = re.search(rf'\b{clave}:\s*"(#[0-9A-Fa-f]{{6}})"', bloque).group(1)
                with self.subTest(familia=familia, tono=tono):
                    self.assertEqual(tonos[tono].upper(), valor.upper())

    def test_el_nivel_solo_se_nombra_si_difiere_del_estado(self):
        self.grave.nombre = "Crítico"
        self.grave.save()
        html = self._correo().html
        self.assertNotIn("nivel Crítico", html)
        self.assertIn("nivel Atención", html)

    def test_las_esquinas_redondeadas_traen_alternativa_para_clientes_sin_corner_shape(self):
        estilos = re.findall(r'style="([^"]*corner-shape:[^"]*)"', self._correo().html)
        self.assertTrue(estilos)
        for estilo in estilos:
            with self.subTest(estilo=estilo[:60]):
                self.assertIn("border-radius", estilo)


class RevisadasEnElCorreoTests(EnvioBase):
    """Una alerta revisada sigue vigente: el correo la informa, marcada, hasta que se cierre sola.

    Ana ve 9 alumnos en 2 cursos: Beto y Carla en I°A (Beto, el más grave, va primero salvo
    que esté revisado) y 7 en II°A.
    """

    FRASE_SIN_REVISADAS = "Tienes 9 alumnos con alertas sin revisar en 2 cursos."

    def _revisar(self, alerta, por=None, cuando=None, nota=None):
        Alerta.objects.filter(pk=alerta.pk).update(
            revisada=True, funcionario_revisa=por, fecha_revision=cuando, nota=nota,
        )

    def _correo(self, funcionario=None):
        return _envio().renderizar_correo(_resumen(funcionario or self.ana))

    def _cuerpos(self, correo):
        return (("texto", correo.texto), ("html", correo.html))

    def test_sin_revisadas_la_frase_y_el_contenido_no_cambian(self):
        for formato, cuerpo in self._cuerpos(self._correo()):
            with self.subTest(formato=formato):
                self.assertIn(self.FRASE_SIN_REVISADAS, cuerpo)
                self.assertNotIn("Revisada", cuerpo)
                self.assertNotIn("vigentes", cuerpo)

    def test_con_algunas_revisadas_la_frase_las_cuenta(self):
        self._revisar(self.beto)
        self._revisar(self.carla)
        for formato, cuerpo in self._cuerpos(self._correo()):
            with self.subTest(formato=formato):
                self.assertIn(
                    "Tienes 9 alumnos con alertas vigentes en 2 cursos: 7 sin revisar y 2 ya revisadas.",
                    cuerpo,
                )

    def test_con_una_sola_revisada_va_en_singular(self):
        self._revisar(self.beto)
        for formato, cuerpo in self._cuerpos(self._correo()):
            with self.subTest(formato=formato):
                self.assertIn(
                    "Tienes 9 alumnos con alertas vigentes en 2 cursos: 8 sin revisar y 1 ya revisada.",
                    cuerpo,
                )

    def test_con_todas_revisadas_lo_dice(self):
        for alerta in Alerta.objects.all():
            self._revisar(alerta)
        correo = self._correo()
        for formato, cuerpo in self._cuerpos(correo):
            with self.subTest(formato=formato):
                self.assertIn(
                    "Tienes 9 alumnos con alertas vigentes en 2 cursos; todas ya fueron revisadas.",
                    cuerpo,
                )
                self.assertNotIn("sin revisar", cuerpo)
        self.assertEqual(correo.asunto, "Alertas de asistencia: 9 alumnos en 2 cursos")

    def test_el_asunto_cuenta_tambien_las_revisadas(self):
        self._revisar(self.beto)
        self.assertEqual(self._correo().asunto, "Alertas de asistencia: 9 alumnos en 2 cursos")

    def test_la_revisada_dice_quien_y_cuando_y_va_despues_de_las_sin_revisar(self):
        revisor = self._funcionario(nombre="Rosa Revisora")
        cuando = timezone.now()
        self._revisar(self.beto, revisor, cuando)
        esperado = f"Revisada por Rosa Revisora el {timezone.localdate(cuando):%d/%m/%Y}"
        correo = self._correo()
        for formato, cuerpo in self._cuerpos(correo):
            with self.subTest(formato=formato):
                self.assertEqual(cuerpo.count(esperado), 1)
                # Beto es el más grave, pero revisado va después de Carla.
                self.assertLess(cuerpo.index("Carla"), cuerpo.index("Beto"))
        self.assertIn(f"alerta del {self._fecha()} · {esperado}", correo.texto)

    def test_sin_datos_de_la_revision_igual_se_marca(self):
        self._revisar(self.beto)
        correo = self._correo()
        for formato, cuerpo in self._cuerpos(correo):
            with self.subTest(formato=formato):
                self.assertEqual(cuerpo.count("Revisada"), 1)
                self.assertNotIn("None", cuerpo)
        self.assertIn(f"alerta del {self._fecha()} · Revisada\n", correo.texto)

    def test_la_nota_de_la_revision_no_sale_en_el_correo(self):
        revisor = self._funcionario(nombre="Rosa Revisora")
        self._revisar(self.beto, revisor, timezone.now(), nota="Habló la familia: caso delicado")
        for formato, cuerpo in self._cuerpos(self._correo()):
            with self.subTest(formato=formato):
                self.assertNotIn("caso delicado", cuerpo)
                self.assertNotIn("Habló la familia", cuerpo)

    def test_el_nombre_del_revisor_se_escapa_en_html_y_no_en_texto(self):
        revisor = self._funcionario(nombre="<b>Rosa</b> & Cía")
        self._revisar(self.beto, revisor, timezone.now())
        correo = self._correo()
        self.assertIn("Revisada por <b>Rosa</b> & Cía el", correo.texto)
        self.assertIn("Revisada por &lt;b&gt;Rosa&lt;/b&gt; &amp; Cía el", correo.html)
        self.assertNotIn("<b>Rosa", correo.html)

    def test_quien_solo_tiene_alertas_revisadas_igual_recibe_el_correo(self):
        solo_grave = self._funcionario(
            self._rol("Rol grave", Rol.ALCANCE_TODOS, estados=[self.grave]), nombre="Solo Grave",
        )
        self._revisar(self.beto)
        correo = self._correo(solo_grave)
        self.assertEqual(correo.asunto, "Alertas de asistencia: 1 alumno en 1 curso")
        self.assertIn("Tienes 1 alumno con alertas vigentes en 1 curso; todas ya fueron revisadas.", correo.texto)
        resultado = _envio().enviar_resumenes([solo_grave])
        self.assertEqual((resultado.enviados, resultado.sin_contenido), (1, 0))
        self.assertEqual([m.to for m in mail.outbox], [[solo_grave.email]])

    def test_una_alerta_cerrada_ya_no_va_aunque_haya_sido_revisada(self):
        solo_grave = self._funcionario(self._rol("Rol grave", Rol.ALCANCE_TODOS, estados=[self.grave]))
        Alerta.objects.filter(pk=self.beto.pk).update(
            revisada=True, fecha_cierre=timezone.now(), motivo_cierre="recuperado",
        )
        self.assertIsNone(_resumen(solo_grave))


class EnviarResumenTests(EnvioBase):
    def test_exito_envia_y_registra(self):
        ahora = timezone.now() - datetime.timedelta(minutes=5)
        resumen = _resumen(self.ana)
        correo = _envio().renderizar_correo(resumen)

        self.assertEqual(_envio().enviar_resumen(resumen, ahora=ahora), _envio().ENVIADO)

        [mensaje] = mail.outbox
        self.assertEqual(mensaje.to, [self.ana.email])
        self.assertEqual(mensaje.from_email, REMITENTE)
        self.assertEqual(mensaje.subject, correo.asunto)
        self.assertEqual(mensaje.body, correo.texto)
        self.assertEqual([tuple(a) for a in mensaje.alternatives], [(correo.html, "text/html")])
        [notificacion] = Notificacion.objects.all()
        self.assertEqual(
            (notificacion.funcionario, notificacion.fecha_envio, notificacion.canal),
            (self.ana, ahora, "email"),
        )
        self.assertEqual(
            set(NotificacionCurso.objects.filter(notificacion=notificacion).values_list("curso_id", flat=True)),
            {self.c1a.pk, self.c2a.pk},
        )

    def test_sin_ahora_usa_la_hora_actual(self):
        antes = timezone.now()
        _envio().enviar_resumen(_resumen(self.ana))
        self.assertGreaterEqual(Notificacion.objects.get().fecha_envio, antes)

    def test_con_destino_va_a_esa_direccion_con_prefijo_y_sin_registro(self):
        resultado = _envio().enviar_resumen(_resumen(self.ana), destino="pruebas@example.cl")
        self.assertEqual(resultado, _envio().ENVIADO)
        [mensaje] = mail.outbox
        self.assertEqual(mensaje.to, ["pruebas@example.cl"])
        self.assertEqual(
            mensaje.subject,
            f"[PRUEBA para {self.ana.email}] Alertas de asistencia: 9 alumnos en 2 cursos",
        )
        self.assertFalse(Notificacion.objects.exists())

    def test_funcionario_sin_correo(self):
        resumen = _resumen(self.ana)
        resumen.funcionario.email = "   "
        with self.assertLogs(LOGGER, level="WARNING") as logs:
            self.assertEqual(_envio().enviar_resumen(resumen), _envio().SIN_CORREO)
        self.assertEqual(len(logs.records), 1)
        self.assertIn(str(self.ana.pk), logs.records[0].getMessage())
        self.assertEqual(mail.outbox, [])
        self.assertFalse(Notificacion.objects.exists())

    @override_settings(EMAIL_BACKEND="alertas.test_envio_alertas.BackendQueFalla")
    def test_fallo_del_backend(self):
        BackendQueFalla.fallan = {self.ana.email}
        with self.assertLogs(LOGGER, level="ERROR") as logs:
            self.assertEqual(_envio().enviar_resumen(_resumen(self.ana)), _envio().FALLIDO)
        [registro] = logs.records
        self.assertIn(str(self.ana.pk), registro.getMessage())
        completo = registro.getMessage() + logging.Formatter().formatException(registro.exc_info)
        for prohibido in (CLAVE, "Beto", "Carla"):
            self.assertNotIn(prohibido, completo)
        self.assertEqual(mail.outbox, [])
        self.assertFalse(Notificacion.objects.exists())

    def test_fallo_del_registro_tras_un_envio_exitoso(self):
        with mock.patch.object(
            NotificacionCurso.objects, "bulk_create", side_effect=RuntimeError("falla del registro"),
        ), self.assertLogs(LOGGER, level="ERROR") as logs:
            resultado = _envio().enviar_resumen(_resumen(self.ana))
        self.assertEqual(resultado, _envio().ENVIADO)
        self.assertEqual(len(mail.outbox), 1)
        [registro] = logs.records
        self.assertIn("no se pudo registrar", registro.getMessage())
        self.assertIn(str(self.ana.pk), registro.getMessage())
        # La transacción del registro se deshizo completa.
        self.assertFalse(Notificacion.objects.exists())


class EnviarResumenesTests(EnvioBase):
    def setUp(self):
        super().setUp()
        self.sin_correo = self._funcionario(self._rol("Rol general 2", recibe_todos=True))
        Funcionario.objects.filter(pk=self.sin_correo.pk).update(email="   ")
        self.sin_permiso = self._funcionario(
            self._rol("Rol general sin permiso", recibe_todos=True, con_permiso=False),
        )

    def test_contadores_y_detalle_por_funcionario(self):
        envio = _envio()
        with self.assertLogs(LOGGER, level="WARNING"):
            resultado = envio.enviar_resumenes()
        self.assertEqual(
            (resultado.enviados, resultado.fallidos, resultado.sin_correo, resultado.sin_contenido),
            (1, 0, 1, 1),
        )
        self.assertEqual(
            [(d.funcionario, d.resultado) for d in resultado.detalle],
            [(self.ana, envio.ENVIADO), (self.otro, envio.SIN_CONTENIDO),
             (self.sin_correo, envio.SIN_CORREO)],
        )
        # Solo los destinatarios con contenido y correo reciben algo.
        self.assertEqual([m.to for m in mail.outbox], [[self.ana.email]])
        self.assertEqual(list(Notificacion.objects.values_list("funcionario_id", flat=True)), [self.ana.pk])

    def test_respeta_el_parametro_funcionarios(self):
        envio = _envio()
        resultado = envio.enviar_resumenes([self.otro])
        self.assertEqual((resultado.enviados, resultado.sin_contenido), (0, 1))
        self.assertEqual(mail.outbox, [])
        resultado = envio.enviar_resumenes(Funcionario.objects.filter(pk=self.ana.pk))
        self.assertEqual([(d.funcionario, d.resultado) for d in resultado.detalle], [(self.ana, envio.ENVIADO)])

    def test_destino_en_todos_los_envios_sin_registro(self):
        resultado = _envio().enviar_resumenes(destino="pruebas@example.cl")
        # Con destino, el funcionario sin correo también recibe la prueba en esa dirección.
        self.assertEqual(resultado.enviados, 2)
        self.assertEqual([m.to for m in mail.outbox], [["pruebas@example.cl"]] * 2)
        self.assertTrue(mail.outbox[1].subject.startswith("[PRUEBA para sin correo] "))
        self.assertFalse(Notificacion.objects.exists())

    @override_settings(EMAIL_BACKEND="alertas.test_envio_alertas.BackendQueFalla")
    def test_un_fallo_no_detiene_a_los_demas(self):
        otra = self._funcionario(self._rol("Rol general 3", recibe_todos=True))
        BackendQueFalla.fallan = {self.ana.email}
        with self.assertLogs(LOGGER, level="WARNING") as logs:
            resultado = _envio().enviar_resumenes([self.ana, otra])
        self.assertEqual((resultado.enviados, resultado.fallidos), (1, 1))
        self.assertEqual([m.to for m in mail.outbox], [[otra.email]])
        self.assertEqual(list(Notificacion.objects.values_list("funcionario_id", flat=True)), [otra.pk])
        self.assertEqual([r.levelname for r in logs.records], ["ERROR"])

    def test_sin_periodo_todos_sin_contenido(self):
        resultado = _envio().enviar_resumenes(hoy=datetime.date(1990, 6, 1))
        self.assertEqual((resultado.enviados, resultado.sin_contenido), (0, 3))
        self.assertEqual(mail.outbox, [])


@override_settings(NOTIFICACIONES_MODO_PRUEBA=True)
class ModoPruebaTests(EnvioBase):
    """Con NOTIFICACIONES_MODO_PRUEBA el correo avisa al inicio a quién le correspondería."""

    def test_aviso_antes_del_saludo_con_nombre_rol_y_correo(self):
        correo = _envio().renderizar_correo(_resumen(self.ana))
        for formato, cuerpo in (("texto", correo.texto), ("html", correo.html)):
            with self.subTest(formato=formato):
                self.assertIn("Hola, Ana Funcionaria", cuerpo)
                aviso = cuerpo.partition("Hola, Ana Funcionaria")[0]
                for esperado in ("Ana Funcionaria", "Rol general", self.ana.email, "prueba"):
                    self.assertIn(esperado, aviso)

    def test_el_asunto_lleva_el_rol(self):
        asunto = _envio().renderizar_correo(_resumen(self.ana)).asunto
        self.assertEqual(asunto, "[PRUEBA: Rol general] Alertas de asistencia: 9 alumnos en 2 cursos")
        self.assertNotRegex(asunto, r"[\r\n]")

    def test_apagado_no_hay_aviso_ni_marca(self):
        with self.settings(NOTIFICACIONES_MODO_PRUEBA=False):
            correo = _envio().renderizar_correo(_resumen(self.ana))
        self.assertNotIn("PRUEBA", correo.asunto + correo.texto + correo.html)
        self.assertTrue(correo.texto.startswith("Hola, Ana Funcionaria"))

    def test_el_html_escapa_el_aviso(self):
        self.ana.nombre = "Ana <b>&</b>"
        html = _envio().renderizar_correo(_resumen(self.ana)).html
        self.assertIn("Ana &lt;b&gt;&amp;&lt;/b&gt;", html.partition("Hola,")[0])
        self.assertNotIn("<b>&</b>", html)

    def test_envio_real_va_al_correo_del_funcionario_con_aviso_y_se_registra(self):
        resultado = _envio().enviar_resumen(_resumen(self.ana))
        self.assertEqual(resultado, _envio().ENVIADO)
        self.assertEqual(len(mail.outbox), 1)
        mensaje = mail.outbox[0]
        self.assertEqual(mensaje.to, [self.ana.email])
        self.assertTrue(mensaje.subject.startswith("[PRUEBA: Rol general] "))
        self.assertIn("Rol general", mensaje.body.partition("Hola,")[0])
        self.assertEqual(Notificacion.objects.filter(funcionario=self.ana).count(), 1)

    def test_con_destino_se_conservan_el_prefijo_el_aviso_y_no_se_registra(self):
        _envio().enviar_resumen(_resumen(self.ana), destino="yo@example.cl")
        mensaje = mail.outbox[0]
        self.assertEqual(mensaje.to, ["yo@example.cl"])
        self.assertTrue(mensaje.subject.startswith(f"[PRUEBA para {self.ana.email}] "))
        self.assertIn("le correspondería", mensaje.body.partition("Hola,")[0])
        self.assertEqual(Notificacion.objects.count(), 0)

    def test_funcionario_sin_cuenta_figura_sin_rol(self):
        sin_cuenta = self._funcionario(None, nombre="Sin Cuenta")
        nombre_del_rol = importlib.import_module("alertas.queries.destinatario_queries").nombre_del_rol
        self.assertEqual(nombre_del_rol(sin_cuenta), "")
        self.assertEqual(nombre_del_rol(self.ana), "Rol general")
        self.assertEqual(_envio()._aviso_prueba(sin_cuenta)["rol"], _envio().SIN_ROL)


@override_settings(NOTIFICACIONES_DESTINO_PRUEBA="yo@example.cl")
class RedireccionPruebaTests(EnvioBase):
    """Con NOTIFICACIONES_DESTINO_PRUEBA todo sale a esa dirección, con el aviso, y se registra."""

    def test_sale_al_destino_con_el_aviso_del_funcionario_real_y_se_registra(self):
        self.assertEqual(_envio().enviar_resumen(_resumen(self.ana)), _envio().ENVIADO)
        [mensaje] = mail.outbox
        self.assertEqual(mensaje.to, ["yo@example.cl"])
        self.assertTrue(mensaje.subject.startswith("[PRUEBA: Rol general] "))
        aviso = mensaje.body.partition("Hola,")[0]
        for esperado in ("Ana Funcionaria", "Rol general", self.ana.email):
            self.assertIn(esperado, aviso)
        self.assertEqual(Notificacion.objects.filter(funcionario=self.ana).count(), 1)

    def test_enviar_resumenes_manda_todo_al_destino(self):
        resultado = _envio().enviar_resumenes([self.ana, self.otro], hoy=self.hoy)
        self.assertEqual((resultado.enviados, resultado.sin_contenido), (1, 1))
        self.assertEqual([m.to for m in mail.outbox], [["yo@example.cl"]])

    def test_funcionario_sin_correo_sigue_siendo_sin_correo(self):
        self.ana.email = ""
        self.assertEqual(_envio().enviar_resumen(_resumen(self.ana)), _envio().SIN_CORREO)
        self.assertEqual(mail.outbox, [])

    def test_el_destino_explicito_gana_y_no_registra(self):
        _envio().enviar_resumen(_resumen(self.ana), destino="otro@example.cl")
        self.assertEqual(mail.outbox[0].to, ["otro@example.cl"])
        self.assertEqual(Notificacion.objects.count(), 0)

    def test_en_blanco_no_redirige_ni_enciende_el_modo_de_prueba(self):
        with self.settings(NOTIFICACIONES_DESTINO_PRUEBA="  "):
            _envio().enviar_resumen(_resumen(self.ana))
        self.assertEqual(mail.outbox[0].to, [self.ana.email])
        self.assertNotIn("PRUEBA", mail.outbox[0].subject)


class IndependenciaTests(TestCase):
    """Los módulos nuevos no importan de monitoreo ni de asistencia, ni nombran roles o estados."""

    MODULOS = (
        "services/formato.py",
        "services/envio_alertas.py",
        "services/programacion_envio.py",
        "services/envio_programado.py",
        "queries/envio_queries.py",
        "tasks.py",
        "management/commands/enviar_resumenes_alertas.py",
    )
    # Etiquetas de los dos niveles de gravedad del correo (las pide el formato), no
    # nombres de Estado: se excluye exactamente esa definición.
    ETIQUETAS_NIVEL = 'ETIQUETAS_NIVEL = {"critico": "Crítico", "atencion": "Atención"}'

    def _codigos(self):
        base = Path(importlib.import_module("alertas").__file__).resolve().parent
        codigos = {modulo: (base / modulo).read_text(encoding="utf-8") for modulo in self.MODULOS}
        self.assertIn(self.ETIQUETAS_NIVEL, codigos["services/formato.py"])
        codigos["services/formato.py"] = codigos["services/formato.py"].replace(self.ETIQUETAS_NIVEL, "")
        return codigos

    def test_no_importan_de_monitoreo_ni_asistencia(self):
        for modulo, codigo in self._codigos().items():
            for app in ("monitoreo", "asistencia"):
                with self.subTest(modulo=modulo, app=app):
                    self.assertIsNone(
                        re.search(rf"^\s*(from|import)\s+{app}\b", codigo, re.MULTILINE)
                    )

    def test_no_nombran_roles_ni_estados(self):
        for modulo, codigo in self._codigos().items():
            for nombre in (
                "asistente social", "trabajadora social", "rector", "inspector", "profesor jefe",
                "óptimo", "adecuado", "atención", "crítico",
            ):
                with self.subTest(modulo=modulo, nombre=nombre):
                    self.assertIsNone(re.search(rf"\b{re.escape(nombre)}\b", codigo.lower()))
