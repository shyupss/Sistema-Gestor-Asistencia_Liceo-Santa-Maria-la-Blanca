"""Simulador de correos de alertas: destinatarios, vista previa y envío de prueba a una dirección escrita.

Parte del escenario de los tests de envío (Ana ve 9 alumnos en 2 cursos; Otro no tiene contenido) y del correo en
memoria de Django. Lo que más importa: una prueba nunca sale a la dirección del funcionario y no deja registro.
"""
import re
from html import unescape
from pathlib import Path

from django.core import mail
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse

from academico.models import Alumno, PeriodoAcademico
from administracion.services import simulador_correos as simulador
from alertas.models import Alerta, Funcionario, Notificacion, NotificacionCurso, Permiso, Rol, RolPermiso
from alertas.services import ver_como
from alertas.services.envio_alertas import ENVIADO, FALLIDO, SIN_CONTENIDO
from alertas.test_envio_alertas import BackendQueFalla, EnvioBase
from inicio.test_utils import crear_funcionario_autenticado

DESTINO = "demo@example.org"
BACKEND_QUE_FALLA = "alertas.test_envio_alertas.BackendQueFalla"
# El atributo `disabled` de un botón (no la clase CSS «disabled:opacity-50»).
ATRIBUTO_DISABLED = re.compile(r"\sdisabled[\s>=]")


def _sin_registros(caso):
    caso.assertEqual(Notificacion.objects.count(), 0)
    caso.assertEqual(NotificacionCurso.objects.count(), 0)


class ServicioTests(EnvioBase):
    def test_las_filas_son_los_destinatarios_con_los_que_tienen_contenido_primero(self):
        filas = simulador.filas_destinatarios(self.hoy)
        self.assertEqual([fila.funcionario for fila in filas], [self.ana, self.otro])
        ana, otro = filas
        self.assertTrue(ana.con_contenido)
        self.assertEqual((ana.total_alumnos, ana.total_cursos), (9, 2))
        self.assertEqual(ana.rol, "Rol general")
        self.assertTrue(ana.tiene_correo)
        self.assertFalse(otro.con_contenido)
        self.assertEqual((otro.total_alumnos, otro.total_cursos), (0, 0))

    def test_el_orden_dentro_de_cada_grupo_es_por_nombre(self):
        zeta = self._funcionario(self._rol("Rol zeta", recibe_todos=True), nombre="Zeta Funcionaria")
        self._funcionario(self._rol("Rol sin contenido b", estados=[self.leve]), nombre="beta sin nada")
        filas = simulador.filas_destinatarios(self.hoy)
        self.assertEqual(
            [fila.funcionario.nombre for fila in filas],
            ["Ana Funcionaria", zeta.nombre, "beta sin nada", "Otro Funcionario"],
        )

    def test_no_aparecen_quienes_no_reciben_alertas(self):
        sin_permiso = self._funcionario(self._rol("Rol sin permiso", con_permiso=False), nombre="Sin permiso")
        self._funcionario(self._rol("Rol de inactivo", recibe_todos=True), nombre="Inactivo", activo=False)
        self._funcionario(self._rol("Rol de cuenta inactiva", recibe_todos=True), nombre="Cuenta inactiva", cuenta_activa=False)
        self._funcionario(None, nombre="Sin cuenta")
        nombres = [fila.funcionario.nombre for fila in simulador.filas_destinatarios(self.hoy)]
        self.assertEqual(nombres, ["Ana Funcionaria", "Otro Funcionario"])
        self.assertNotIn(sin_permiso.nombre, nombres)

    def test_sin_periodo_vigente_nadie_tiene_contenido(self):
        PeriodoAcademico.objects.all().delete()
        self.assertFalse(simulador.hay_periodo_vigente(self.hoy))
        self.assertTrue(all(not fila.con_contenido for fila in simulador.filas_destinatarios(self.hoy)))

    def test_hay_periodo_vigente_con_el_periodo_de_hoy(self):
        self.assertTrue(simulador.hay_periodo_vigente(self.hoy))

    def test_fila_de_un_destinatario_y_de_quien_no_lo_es(self):
        self.assertEqual(simulador.fila_de(self.ana.pk).funcionario, self.ana)
        self.assertFalse(simulador.fila_de(self.otro.pk).con_contenido)
        sin_permiso = self._funcionario(self._rol("Rol sin permiso", con_permiso=False))
        self.assertIsNone(simulador.fila_de(sin_permiso.pk))
        self.assertIsNone(simulador.fila_de(999999))

    def test_destino_valido_se_limpia_de_espacios(self):
        self.assertEqual(simulador.validar_destino("  demo@example.org \n"), "demo@example.org")

    def test_destinos_invalidos(self):
        casos = {
            "vacío": "", "solo espacios": "   ", "nada": None, "sin arroba": "demo.example.org",
            "sin dominio": "demo@", "dos direcciones": "a@example.org, b@example.org",
            "con espacios": "de mo@example.org", "inyección de cabecera": "a@example.org\nBcc: b@example.org",
            "muy largo": "a" * 250 + "@example.org",
        }
        for nombre, texto in casos.items():
            with self.subTest(caso=nombre), self.assertRaises(ValidationError):
                simulador.validar_destino(texto)

    def test_el_mensaje_de_destino_invalido_no_repite_lo_escrito(self):
        with self.assertRaises(ValidationError) as contexto:
            simulador.validar_destino("<script>alert(1)</script>")
        self.assertNotIn("script", contexto.exception.messages[0])

    @override_settings(NOTIFICACIONES_DESTINO_PRUEBA="buzon-de-pruebas@example.org")
    def test_el_destino_sugerido_es_el_de_pruebas_del_servidor(self):
        self.assertEqual(simulador.destino_sugerido(self.ana), "buzon-de-pruebas@example.org")

    def test_sin_destino_de_pruebas_se_sugiere_el_correo_del_usuario(self):
        self.assertEqual(simulador.destino_sugerido(self.ana), self.ana.email)
        self.assertEqual(simulador.destino_sugerido(None), "")

    def test_el_correo_de_prueba_lleva_el_prefijo_con_el_correo_real(self):
        correo = simulador.correo_de_prueba(simulador.fila_de(self.ana.pk))
        self.assertEqual(correo.asunto, f"[PRUEBA para {self.ana.email}] Alertas de asistencia: 9 alumnos en 2 cursos")
        self.assertIn("Beto", correo.html)
        self.assertIn("Beto", correo.texto)

    def test_el_prefijo_dice_sin_correo_si_el_funcionario_no_tiene(self):
        # La base exige un correo no vacío: se prueba con el objeto en memoria.
        fila = simulador.fila_de(self.ana.pk)
        fila.funcionario.email = ""
        correo = simulador.correo_de_prueba(fila)
        self.assertTrue(correo.asunto.startswith("[PRUEBA para sin correo] "))

    def test_enviar_prueba_va_solo_a_la_direccion_escrita_y_no_registra_nada(self):
        resultado = simulador.enviar_prueba(simulador.fila_de(self.ana.pk), DESTINO)
        self.assertEqual(resultado, ENVIADO)
        self.assertEqual(len(mail.outbox), 1)
        enviado = mail.outbox[0]
        self.assertEqual(enviado.to, [DESTINO])
        self.assertEqual(enviado.cc + enviado.bcc, [])
        self.assertTrue(enviado.subject.startswith(f"[PRUEBA para {self.ana.email}] "))
        self.assertNotIn(self.ana.email, enviado.to)
        _sin_registros(self)

    @override_settings(NOTIFICACIONES_DESTINO_PRUEBA="buzon-de-pruebas@example.org")
    def test_la_direccion_escrita_manda_sobre_la_de_pruebas_del_servidor(self):
        simulador.enviar_prueba(simulador.fila_de(self.ana.pk), DESTINO)
        self.assertEqual(mail.outbox[0].to, [DESTINO])

    def test_enviar_prueba_funciona_aunque_el_funcionario_no_tenga_correo(self):
        fila = simulador.fila_de(self.ana.pk)
        fila.funcionario.email = ""
        self.assertEqual(simulador.enviar_prueba(fila, DESTINO), ENVIADO)
        self.assertEqual(mail.outbox[0].to, [DESTINO])
        self.assertTrue(mail.outbox[0].subject.startswith("[PRUEBA para sin correo] "))

    def test_sin_contenido_no_se_envia_nada(self):
        resultado = simulador.enviar_prueba(simulador.fila_de(self.otro.pk), DESTINO)
        self.assertEqual(resultado, SIN_CONTENIDO)
        self.assertEqual(mail.outbox, [])

    @override_settings(EMAIL_BACKEND=BACKEND_QUE_FALLA)
    def test_un_fallo_del_servidor_de_correo_se_informa(self):
        BackendQueFalla.fallan = {DESTINO}
        self.assertEqual(simulador.enviar_prueba(simulador.fila_de(self.ana.pk), DESTINO), FALLIDO)
        _sin_registros(self)

    def test_enviar_pruebas_manda_una_por_destinatario_con_contenido_todas_a_la_direccion_escrita(self):
        resultado = simulador.enviar_pruebas(DESTINO, hoy=self.hoy)
        self.assertEqual((resultado.enviados, resultado.fallidos, resultado.sin_contenido), (1, 0, 1))
        self.assertEqual([correo.to for correo in mail.outbox], [[DESTINO]])
        _sin_registros(self)

    def test_enviar_pruebas_con_varios_destinatarios(self):
        otra = self._funcionario(self._rol("Rol de Otra", recibe_todos=True), nombre="Otra Funcionaria")
        resultado = simulador.enviar_pruebas(DESTINO, hoy=self.hoy)
        self.assertEqual(resultado.enviados, 2)
        self.assertEqual({tuple(correo.to) for correo in mail.outbox}, {(DESTINO,)})
        asuntos = " ".join(correo.subject for correo in mail.outbox)
        self.assertIn(otra.email, asuntos)
        self.assertIn(self.ana.email, asuntos)
        _sin_registros(self)

    @override_settings(EMAIL_BACKEND=BACKEND_QUE_FALLA)
    def test_enviar_pruebas_con_fallo_cuenta_los_fallidos(self):
        BackendQueFalla.fallan = {DESTINO}
        resultado = simulador.enviar_pruebas(DESTINO, hoy=self.hoy)
        self.assertEqual((resultado.enviados, resultado.fallidos), (0, 1))


class VistasBase(EnvioBase):
    """Además del escenario de envíos, un administrador con `cargar_datos` con la sesión iniciada."""

    def setUp(self):
        super().setUp()
        self.admin = crear_funcionario_autenticado(self.client, permisos=("cargar_datos",))

    def _lista(self):
        return reverse("simulador_correos")

    def _enviar(self, funcionario, destino=DESTINO, **extra):
        datos = {} if destino is None else {"destino": destino}
        return self.client.post(
            reverse("simulador_correo_enviar", args=[funcionario.pk]), datos, follow=True, **extra,
        )

    def _enviar_todos(self, destino=DESTINO):
        datos = {} if destino is None else {"destino": destino}
        return self.client.post(reverse("simulador_correos_enviar_todos"), datos, follow=True)


class ListaTests(VistasBase):
    def test_la_pagina_lista_los_destinatarios(self):
        respuesta = self.client.get(self._lista())
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Ana Funcionaria")
        self.assertContains(respuesta, "Otro Funcionario")
        self.assertContains(respuesta, "Rol general")
        self.assertContains(respuesta, "Con alertas")
        self.assertContains(respuesta, "Sin alertas hoy")
        self.assertContains(respuesta, "Enviar todos (1)")
        self.assertNotContains(respuesta, reverse("simulador_correo_vista_previa", args=[self.admin.pk]))

    def test_sin_destino_de_pruebas_la_direccion_es_la_del_usuario(self):
        self.assertContains(self.client.get(self._lista()), f'value="{self.admin.email}"')

    @override_settings(NOTIFICACIONES_DESTINO_PRUEBA="buzon-de-pruebas@example.org")
    def test_con_destino_de_pruebas_viene_escrito_de_antemano(self):
        self.assertContains(self.client.get(self._lista()), 'value="buzon-de-pruebas@example.org"')

    def test_el_destino_enviado_queda_escrito_para_la_proxima_vez(self):
        self._enviar_todos(DESTINO)
        self.assertContains(self.client.get(self._lista()), f'value="{DESTINO}"')

    def test_el_boton_de_cada_destinatario_se_apaga_si_no_hay_contenido(self):
        html = self.client.get(self._lista()).content.decode()
        fila_otro = html.split("Otro Funcionario", 1)[1].split("</tr>", 1)[0]
        fila_ana = html.split("Ana Funcionaria", 1)[1].split("</tr>", 1)[0]
        self.assertRegex(fila_otro, ATRIBUTO_DISABLED)
        self.assertNotRegex(fila_ana, ATRIBUTO_DISABLED)

    def test_sin_periodo_vigente_avisa_y_apaga_enviar_todos(self):
        PeriodoAcademico.objects.all().delete()
        respuesta = self.client.get(self._lista())
        self.assertContains(respuesta, "No hay un período académico vigente")
        self.assertContains(respuesta, "Enviar todos (0)")
        self.assertRegex(respuesta.content.decode(), r"<button[^>]*\sdisabled[\s>][^>]*>\s*<i[^>]*></i>\s*Enviar todos")

    def test_con_contenido_enviar_todos_esta_habilitado(self):
        html = self.client.get(self._lista()).content.decode()
        self.assertNotRegex(html, r"<button[^>]*\sdisabled[\s>][^>]*>\s*<i[^>]*></i>\s*Enviar todos")

    def test_sin_destinatarios_lo_dice(self):
        RolPermiso.objects.filter(permiso__codigo="revisar_alertas").delete()
        self.assertContains(self.client.get(self._lista()), "nadie recibe correos")

    def test_el_nombre_se_escapa(self):
        Funcionario.objects.filter(pk=self.ana.pk).update(nombre="<b>Ana</b>")
        respuesta = self.client.get(self._lista())
        self.assertContains(respuesta, "&lt;b&gt;Ana&lt;/b&gt;")
        self.assertNotContains(respuesta, "<b>Ana</b>")

    def test_hay_un_acceso_desde_administracion(self):
        self.assertContains(self.client.get(reverse("administracion")), self._lista())


class VistaPreviaTests(VistasBase):
    def _previa(self, funcionario):
        return self.client.get(reverse("simulador_correo_vista_previa", args=[funcionario.pk]))

    def test_muestra_el_asunto_el_cuerpo_y_no_envia_nada(self):
        respuesta = self._previa(self.ana)
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, f"[PRUEBA para {self.ana.email}] Alertas de asistencia: 9 alumnos en 2 cursos")
        self.assertContains(respuesta, "Beto")
        self.assertContains(respuesta, 'sandbox=""')
        self.assertEqual(mail.outbox, [])
        _sin_registros(self)

    def test_el_html_del_correo_va_escapado_dentro_del_marco(self):
        """El correo trae comillas y etiquetas: sin escapar rompería el atributo y la página."""
        respuesta = self._previa(self.ana)
        html = respuesta.content.decode()
        marco = re.search(r'srcdoc="([^"]*)"', html)
        self.assertIsNotNone(marco)
        esperado = simulador.correo_de_prueba(simulador.fila_de(self.ana.pk)).html
        self.assertIn('"', esperado)
        self.assertEqual(unescape(marco.group(1)), esperado)
        self.assertNotIn("<table", html)

    def test_un_nombre_con_etiquetas_no_se_ejecuta_en_la_vista_previa(self):
        Alumno.objects.filter(nombre="Beto").update(nombre="<script>alert(1)</script>")
        html = self._previa(self.ana).content.decode()
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_el_texto_plano_va_escapado(self):
        Alumno.objects.filter(nombre="Beto").update(nombre="<img src=x onerror=alert(1)>")
        html = self._previa(self.ana).content.decode()
        self.assertNotIn("<img src=x", html)

    def test_ofrece_enviar_la_prueba_a_una_direccion(self):
        respuesta = self._previa(self.ana)
        self.assertContains(respuesta, reverse("simulador_correo_enviar", args=[self.ana.pk]))
        self.assertContains(respuesta, 'name="destino"')

    def test_sin_contenido_lo_explica_y_no_ofrece_enviar(self):
        respuesta = self._previa(self.otro)
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "no recibiría ningún correo")
        self.assertNotContains(respuesta, "Enviar prueba")

    def test_quien_no_recibe_alertas_da_404(self):
        self.assertEqual(self._previa(self.admin).status_code, 404)
        self.assertEqual(self.client.get(reverse("simulador_correo_vista_previa", args=[999999])).status_code, 404)


class EnvioPruebaTests(VistasBase):
    def test_enviar_prueba_sale_solo_a_la_direccion_escrita(self):
        respuesta = self._enviar(self.ana)
        self.assertContains(respuesta, f"Correo de prueba de Ana Funcionaria enviado a {DESTINO}.")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [DESTINO])
        self.assertTrue(mail.outbox[0].subject.startswith(f"[PRUEBA para {self.ana.email}] "))
        _sin_registros(self)

    def test_el_envio_redirige_a_la_lista(self):
        respuesta = self.client.post(reverse("simulador_correo_enviar", args=[self.ana.pk]), {"destino": DESTINO})
        self.assertRedirects(respuesta, self._lista())

    def test_sin_direccion_o_con_una_invalida_no_se_envia(self):
        for nombre, destino in {"sin campo": None, "vacío": "", "inválido": "no-es-un-correo"}.items():
            with self.subTest(caso=nombre):
                respuesta = self._enviar(self.ana, destino)
                self.assertEqual(mail.outbox, [])
                self.assertContains(respuesta, "alert-circle")
        self.assertContains(self._enviar(self.ana, "no-es-un-correo"), "no es un correo válido")
        self.assertContains(self._enviar(self.ana, ""), "Escribe la dirección")

    def test_una_direccion_invalida_no_queda_guardada_para_la_proxima(self):
        self._enviar(self.ana, "no-es-un-correo")
        self.assertNotContains(self.client.get(self._lista()), "no-es-un-correo")

    def test_sin_contenido_no_envia_y_lo_dice(self):
        respuesta = self._enviar(self.otro)
        self.assertContains(respuesta, "no tiene alertas que informar hoy")
        self.assertEqual(mail.outbox, [])

    def test_quien_no_recibe_alertas_da_404_y_no_envia(self):
        respuesta = self.client.post(reverse("simulador_correo_enviar", args=[self.admin.pk]), {"destino": DESTINO})
        self.assertEqual(respuesta.status_code, 404)
        self.assertEqual(mail.outbox, [])

    @override_settings(EMAIL_BACKEND=BACKEND_QUE_FALLA)
    def test_si_el_servidor_de_correo_falla_lo_dice(self):
        BackendQueFalla.fallan = {DESTINO}
        respuesta = self._enviar(self.ana)
        self.assertContains(respuesta, "No se pudo enviar el correo de prueba de Ana Funcionaria")
        _sin_registros(self)

    def test_solo_acepta_post(self):
        url = reverse("simulador_correo_enviar", args=[self.ana.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(mail.outbox, [])

    def test_la_direccion_del_funcionario_nunca_recibe_nada(self):
        self._enviar(self.ana)
        self._enviar_todos()
        destinatarios = {direccion for correo in mail.outbox for direccion in correo.to + correo.cc + correo.bcc}
        self.assertEqual(destinatarios, {DESTINO})

    @override_settings(NOTIFICACIONES_DESTINO_PRUEBA="buzon-de-pruebas@example.org")
    def test_con_destino_de_pruebas_en_el_servidor_manda_lo_escrito(self):
        self._enviar(self.ana)
        self.assertEqual(mail.outbox[0].to, [DESTINO])


class EnvioATodosTests(VistasBase):
    def test_envia_a_los_que_tienen_contenido_y_lo_informa(self):
        respuesta = self._enviar_todos()
        self.assertContains(respuesta, f"1 correo de prueba enviado a {DESTINO}.")
        self.assertEqual([correo.to for correo in mail.outbox], [[DESTINO]])
        _sin_registros(self)

    def test_con_varios_el_mensaje_va_en_plural(self):
        self._funcionario(self._rol("Rol de Otra", recibe_todos=True), nombre="Otra Funcionaria")
        respuesta = self._enviar_todos()
        self.assertContains(respuesta, f"2 correos de prueba enviados a {DESTINO}.")
        self.assertEqual(len(mail.outbox), 2)

    def test_sin_direccion_valida_no_envia_nada(self):
        for destino in (None, "", "xx"):
            with self.subTest(destino=destino):
                self._enviar_todos(destino)
                self.assertEqual(mail.outbox, [])

    def test_si_nadie_tiene_contenido_lo_dice(self):
        Alerta.objects.all().delete()
        respuesta = self._enviar_todos()
        self.assertContains(respuesta, "Ningún destinatario tiene alertas que informar hoy")
        self.assertEqual(mail.outbox, [])

    @override_settings(EMAIL_BACKEND=BACKEND_QUE_FALLA)
    def test_si_el_servidor_de_correo_falla_lo_dice(self):
        BackendQueFalla.fallan = {DESTINO}
        respuesta = self._enviar_todos()
        self.assertContains(respuesta, "No se pudo enviar 1 correo.")
        self.assertNotContains(respuesta, "correo de prueba enviado")

    def test_solo_acepta_post(self):
        self.assertEqual(self.client.get(reverse("simulador_correos_enviar_todos")).status_code, 405)


class PermisosYSoloLecturaTests(EnvioBase):
    def test_sin_cargar_datos_no_se_ve_ni_se_envia(self):
        crear_funcionario_autenticado(self.client)
        self.assertEqual(self.client.get(reverse("simulador_correos")).status_code, 403)
        self.assertEqual(
            self.client.get(reverse("simulador_correo_vista_previa", args=[self.ana.pk])).status_code, 403,
        )
        self.assertEqual(
            self.client.post(reverse("simulador_correo_enviar", args=[self.ana.pk]), {"destino": DESTINO}).status_code, 403,
        )
        self.assertEqual(
            self.client.post(reverse("simulador_correos_enviar_todos"), {"destino": DESTINO}).status_code, 403,
        )
        self.assertEqual(mail.outbox, [])

    def test_otro_permiso_no_alcanza(self):
        crear_funcionario_autenticado(self.client, permisos=("revisar_alertas", "configurar_umbrales"))
        self.assertEqual(self.client.get(reverse("simulador_correos")).status_code, 403)

    def test_en_ver_como_se_puede_mirar_pero_no_enviar(self):
        crear_funcionario_autenticado(self.client, permisos=("cargar_datos", ver_como.PERMISO_VER_COMO))
        rol = Rol.objects.create(nombre="Rol simulado", alcance=Rol.ALCANCE_TODOS)
        permiso, _ = Permiso.objects.get_or_create(codigo="cargar_datos", defaults={"nombre": "Cargar datos"})
        RolPermiso.objects.create(rol=rol, permiso=permiso)
        sesion = self.client.session
        sesion[ver_como.CLAVE_SESION] = {"rol_id": rol.pk, "cursos": []}
        sesion.save()
        self.assertEqual(self.client.get(reverse("simulador_correos")).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("simulador_correo_vista_previa", args=[self.ana.pk])).status_code, 200,
        )
        for nombre, argumentos in (("simulador_correo_enviar", [self.ana.pk]), ("simulador_correos_enviar_todos", [])):
            with self.subTest(ruta=nombre):
                respuesta = self.client.post(reverse(nombre, args=argumentos), {"destino": DESTINO})
                self.assertEqual(respuesta.status_code, 403)
                self.assertIn("solo lectura", respuesta.content.decode())
        self.assertEqual(mail.outbox, [])


class ServidorTests(EnvioBase):
    def test_gunicorn_espera_lo_suficiente_para_enviar_varios_correos(self):
        entrypoint = (Path(__file__).resolve().parent.parent / "entrypoint.sh").read_text(encoding="utf-8")
        self.assertIn("--timeout ${GUNICORN_TIMEOUT:-120}", entrypoint)
        self.assertNotIn("\r", entrypoint)
