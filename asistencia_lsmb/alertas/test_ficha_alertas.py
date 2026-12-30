"""Pestaña "Alertas" de las fichas del alumno y del curso: estado real de cada alerta y botón "Marcar como revisada".

Cubre el servicio de filas (alertas.services.ficha_alertas), la regla `puede_revisar` (la misma de
marcar_revisada), la página y el recorrido completo: abrir la ficha, revisar por el endpoint y volver a abrirla.
El comportamiento del JS del componente no se prueba aquí (el proyecto no tiene pruebas de JS).
"""
import re
from pathlib import Path

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from alertas.models import Alerta, EstadoAlumno, FuncionarioCurso
from alertas.services import alertas_service, ficha_alertas
from alertas.services.alertas_service import AlertaError, puede_revisar
from alertas.services.ficha_alertas import CERRADA, PENDIENTE, REVISADA, filas_alertas
from alertas.templatetags import ficha_alertas as tag_ficha_alertas
from alertas.test_revision_alertas import RevisionBase, UN_DIA
from inicio.test_utils import autenticar_funcionario

# El storage con manifest de producción no tiene entradas en el entorno de test.
STORAGES_TEST = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
BOTON = "Marcar como revisada"
PENDIENTE_SISTEMA = "Pendiente de revisión · Sistema"
SCRIPT = "alertas/js/revision_alerta.js"


class FichaBase(RevisionBase):
    def _cerrar(self, alerta=None, motivo="recuperado", **campos):
        alerta = alerta or self.alerta
        Alerta.objects.filter(pk=alerta.pk).update(
            fecha_cierre=self.ahora, motivo_cierre=motivo, **campos,
        )
        alerta.refresh_from_db()
        return alerta

    def _alerta_cerrada_antigua(self, dias, periodo=None, **campos):
        """Alerta cerrada de hace `dias` días (el orden de la ficha es de la más nueva a la más antigua)."""
        alerta = self._alerta(self.alumno, periodo=periodo, fecha_cierre=self.ahora, motivo_cierre="cambio_estado", **campos)
        Alerta.objects.filter(pk=alerta.pk).update(fecha_creacion=self.ahora - dias * UN_DIA)
        alerta.refresh_from_db()
        return alerta

    def _filas(self, funcionario=None):
        qs = Alerta.objects.filter(alumno=self.alumno).order_by("-fecha_creacion", "-pk")
        return filas_alertas(qs, funcionario, self.ahora)

    def _fila(self, alerta, funcionario=None):
        return next(f for f in self._filas(funcionario) if f["id"] == alerta.pk)


class PuedeRevisarTests(FichaBase):
    def test_funcionario_con_permiso_y_alcance_puede_revisar_una_alerta_pendiente(self):
        self.assertTrue(puede_revisar(self.alerta, self.revisor, self.ahora))

    def test_funcionario_con_alcance_todos_puede_revisar(self):
        todos = self._funcionario(2, self.rol_todos)
        self.assertTrue(puede_revisar(self.alerta, todos, self.ahora))

    def test_sin_funcionario_no_se_puede_revisar(self):
        self.assertFalse(puede_revisar(self.alerta, None, self.ahora))

    def test_sin_permiso_no(self):
        self.assertFalse(puede_revisar(self.alerta, self._funcionario(2, self.rol_sin_permiso), self.ahora))

    def test_curso_fuera_de_alcance_no(self):
        otro = self._funcionario(2, self.rol_seleccionados)
        FuncionarioCurso.objects.create(funcionario=otro, curso=self.otro_curso)
        self.assertFalse(puede_revisar(self.alerta, otro, self.ahora))

    def test_alerta_cerrada_no(self):
        self._cerrar()
        self.assertFalse(puede_revisar(self.alerta, self.revisor, self.ahora))

    def test_alerta_ya_revisada_no(self):
        self._revisar()
        self.alerta.refresh_from_db()
        self.assertFalse(puede_revisar(self.alerta, self.revisor, self.ahora))

    def test_alerta_de_un_periodo_donde_el_alumno_no_tiene_curso_no(self):
        otra = self._alerta(self.alumno, periodo=self.otro_periodo)
        self.assertFalse(puede_revisar(otra, self.revisor, self.ahora))

    def test_coincide_con_lo_que_acepta_marcar_revisada(self):
        """Si el botón se ofrece, el servidor acepta la revisión; si no, la rechazaría."""
        con_otro_curso = self._funcionario(3, self.rol_seleccionados)
        FuncionarioCurso.objects.create(funcionario=con_otro_curso, curso=self.otro_curso)
        funcionarios = {
            "revisor": self.revisor,
            "alcance todos": self._funcionario(2, self.rol_todos),
            "otro curso": con_otro_curso,
            "sin permiso": self._funcionario(4, self.rol_sin_permiso),
        }
        for nombre, funcionario in funcionarios.items():
            with self.subTest(funcionario=nombre):
                self._sin_revisar()
                self.alerta.refresh_from_db()
                esperado = puede_revisar(self.alerta, funcionario, self.ahora)
                try:
                    alertas_service.marcar_revisada(self.alerta, funcionario, ahora=self.ahora)
                    aceptada = True
                except AlertaError:
                    aceptada = False
                self.assertEqual(esperado, aceptada)


class FilasAlertasTests(FichaBase):
    def test_cada_fila_trae_el_alumno(self):
        fila = self._fila(self.alerta)
        self.assertEqual(fila["alumno_id"], self.alumno.pk)
        self.assertEqual(fila["alumno_nombre"], "Alumno 1")

    def test_evaluar_varias_alertas_a_la_vez_da_lo_mismo_que_una_por_una(self):
        """El permiso y el alcance se reutilizan entre filas, sin cambiar el resultado de ninguna."""
        otros = [self._alumno(numero) for numero in (2, 3)]
        self._matricula(otros[0], self.curso)
        self._matricula(otros[1], self.otro_curso)  # curso fuera del alcance del revisor
        alertas = [self.alerta] + [self._alerta(alumno) for alumno in otros]
        por_fila = {f["id"]: f["puede_revisar"] for f in self._filas_de(Alerta.objects.filter(pk__in=[a.pk for a in alertas]))}
        por_alerta = {a.pk: puede_revisar(a, self.revisor, self.ahora) for a in alertas}
        self.assertEqual(por_fila, por_alerta)
        self.assertIn(False, por_fila.values())
        self.assertIn(True, por_fila.values())

    def _filas_de(self, qs):
        return filas_alertas(qs.order_by("pk"), self.revisor, self.ahora)

    def test_alerta_pendiente(self):
        fila = self._fila(self.alerta, self.revisor)
        self.assertEqual(fila["situacion"], PENDIENTE)
        self.assertEqual(fila["estado"], "Bajo")
        self.assertTrue(fila["vigente"])
        self.assertFalse(fila["revisada"])
        self.assertIsNone(fila["revisada_por"])
        self.assertIsNone(fila["motivo_cierre"])
        self.assertEqual(fila["nota"], "")
        self.assertTrue(fila["puede_revisar"])

    def test_alerta_revisada_conserva_quien_cuando_y_la_nota(self):
        self._revisar(nota="Se habló con el apoderado")
        fila = self._fila(self.alerta, self.revisor)
        self.assertEqual(fila["situacion"], REVISADA)
        self.assertTrue(fila["vigente"])
        self.assertTrue(fila["revisada"])
        self.assertEqual(fila["revisada_por"], "Funcionario 1")
        self.assertEqual(fila["fecha_revision"], self.ahora)
        self.assertEqual(fila["nota"], "Se habló con el apoderado")
        self.assertFalse(fila["puede_revisar"])

    def test_alerta_cerrada_muestra_el_motivo_y_no_se_ofrece_revisar(self):
        self._cerrar(motivo="recuperado")
        fila = self._fila(self.alerta, self.revisor)
        self.assertEqual(fila["situacion"], CERRADA)
        self.assertFalse(fila["vigente"])
        self.assertEqual(fila["motivo_cierre"], "Recuperado")
        self.assertEqual(fila["fecha_cierre"], self.ahora)
        self.assertFalse(fila["puede_revisar"])

    def test_alerta_revisada_y_despues_cerrada_conserva_la_revision(self):
        self._revisar(nota="Seguimiento acordado")
        self._cerrar(motivo="cambio_estado")
        fila = self._fila(self.alerta, self.revisor)
        self.assertEqual(fila["situacion"], CERRADA)
        self.assertEqual(fila["motivo_cierre"], "Cambio de estado")
        self.assertTrue(fila["revisada"])
        self.assertEqual(fila["revisada_por"], "Funcionario 1")
        self.assertEqual(fila["nota"], "Seguimiento acordado")

    def test_mantiene_el_orden_del_queryset(self):
        antigua = self._alerta_cerrada_antigua(10)
        mas_antigua = self._alerta_cerrada_antigua(20)
        self.assertEqual(
            [f["id"] for f in self._filas(self.revisor)], [self.alerta.pk, antigua.pk, mas_antigua.pk],
        )

    def test_sin_funcionario_nadie_puede_revisar(self):
        self.assertFalse(any(f["puede_revisar"] for f in self._filas(None)))

    def test_alerta_de_otro_periodo_sin_curso_no_ofrece_revisar(self):
        otra = self._alerta(self.alumno, periodo=self.otro_periodo)
        self.assertFalse(self._fila(otra, self.revisor)["puede_revisar"])
        self.assertTrue(self._fila(self.alerta, self.revisor)["puede_revisar"])

    def test_sin_alertas_devuelve_lista_vacia(self):
        self.assertEqual(filas_alertas(Alerta.objects.none(), self.revisor), [])

    def test_las_consultas_no_crecen_con_el_historial(self):
        """El historial cerrado no suma consultas: estado y revisor vienen en la misma consulta."""
        def consultas():
            with CaptureQueriesContext(connection) as capturadas:
                self._filas(self.revisor)
            return len(capturadas)

        self._alerta_cerrada_antigua(10, revisada=True, funcionario_revisa=self.revisor)
        con_una = consultas()
        for dias in (20, 30, 40, 50):
            self._alerta_cerrada_antigua(dias, revisada=True, funcionario_revisa=self.revisor)
        self.assertEqual(consultas(), con_una)


@override_settings(STORAGES=STORAGES_TEST)
class FichaEnLaPaginaTests(FichaBase):
    def _ficha(self):
        respuesta = self.client.get(reverse("perfil_alumno", args=[self.alumno.pk]), {"tab": "alertas"})
        self.assertEqual(respuesta.status_code, 200)
        return respuesta

    def test_ofrece_el_boton_a_quien_puede_revisar(self):
        respuesta = self._ficha()
        self.assertContains(respuesta, BOTON)
        self.assertContains(respuesta, f'data-alerta-id="{self.alerta.pk}"')
        self.assertContains(respuesta, reverse("alerta_revisar", args=[self.alerta.pk]))
        self.assertContains(respuesta, "x-data=\"revisionAlerta(")
        self.assertContains(respuesta, f'aria-controls="revision-{self.alerta.pk}"')
        self.assertContains(respuesta, f'for="nota-{self.alerta.pk}"')
        self.assertContains(respuesta, PENDIENTE_SISTEMA)

    def test_el_componente_recibe_la_url_el_token_csrf_y_el_largo_maximo_de_la_nota(self):
        # La campana del header también entrega un token: se mira la configuración del componente de la fila.
        url = reverse("alerta_revisar", args=[self.alerta.pk])
        patron = (
            rf"revisionAlerta\(\{{ url: '{re.escape(url)}', csrf: '[A-Za-z0-9]{{32,}}', "
            rf"notaMaxima: {alertas_service.NOTA_MAXIMA} \}}\)"
        )
        self.assertRegex(self._ficha().content.decode(), patron)

    def test_carga_el_script_una_sola_vez(self):
        self.assertEqual(self._ficha().content.decode().count(SCRIPT), 1)

    def test_sin_sesion_la_ficha_del_alumno_redirige_al_login(self):
        self.client.logout()
        ruta = reverse("perfil_alumno", args=[self.alumno.pk])
        respuesta = self.client.get(ruta, {"tab": "alertas"})
        self.assertRedirects(
            respuesta,
            f"/?next={ruta}%3Ftab%3Dalertas",
            fetch_redirect_response=False,
        )

    def test_sin_permiso_no_hay_boton(self):
        sin_permiso = self._funcionario(2, self.rol_sin_permiso)
        autenticar_funcionario(self.client, sin_permiso)
        respuesta = self._ficha()
        self.assertContains(respuesta, PENDIENTE_SISTEMA)
        self.assertNotContains(respuesta, BOTON)
        self.assertNotContains(respuesta, SCRIPT)

    def test_la_ficha_de_un_alumno_fuera_de_alcance_redirige_con_mensaje(self):
        otro = self._funcionario(2, self.rol_seleccionados)
        FuncionarioCurso.objects.create(funcionario=otro, curso=self.otro_curso)
        autenticar_funcionario(self.client, otro)
        respuesta = self.client.get(reverse("perfil_alumno", args=[self.alumno.pk]), {"tab": "alertas"}, follow=True)
        self.assertRedirects(respuesta, reverse("alumnos"))
        self.assertContains(respuesta, "No tienes acceso a la ficha de este alumno.")

    def test_alerta_cerrada_muestra_el_motivo_sin_boton_ni_pendiente(self):
        self._cerrar(motivo="recuperado")
        respuesta = self._ficha()
        self.assertContains(respuesta, "Cerrada · Recuperado")
        self.assertNotContains(respuesta, BOTON)
        self.assertNotContains(respuesta, "Pendiente de revisión")
        self.assertNotContains(respuesta, SCRIPT)

    def test_alerta_revisada_muestra_quien_la_reviso_y_la_nota_sin_boton(self):
        self._revisar(nota="Plan de seguimiento acordado")
        respuesta = self._ficha()
        self.assertContains(respuesta, "Revisada")
        self.assertContains(respuesta, "Funcionario 1")
        self.assertContains(respuesta, "Plan de seguimiento acordado")
        self.assertNotContains(respuesta, BOTON)
        self.assertNotContains(respuesta, "Pendiente de revisión")
        self.assertNotContains(respuesta, SCRIPT)

    def test_la_nota_guardada_se_escapa(self):
        self._revisar(nota="<script>alert(1)</script>")
        respuesta = self._ficha()
        self.assertContains(respuesta, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(respuesta, "<script>alert(1)</script>")

    def test_alumno_sin_alertas_muestra_el_texto_vacio(self):
        otro = self._alumno(2)
        self._matricula(otro, self.curso)
        respuesta = self.client.get(reverse("perfil_alumno", args=[otro.pk]), {"tab": "alertas"})
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "No hay alertas registradas.")
        self.assertNotContains(respuesta, BOTON)

    def test_con_historial_solo_la_alerta_pendiente_tiene_boton(self):
        self._alerta_cerrada_antigua(10)
        self._alerta_cerrada_antigua(20, revisada=True, funcionario_revisa=self.revisor)
        respuesta = self._ficha()
        self.assertEqual(respuesta.content.decode().count(BOTON), 1)
        self.assertEqual(respuesta.content.decode().count("Cerrada · Cambio de estado"), 2)

    def test_la_ficha_del_alumno_no_repite_el_nombre_del_alumno_en_cada_fila(self):
        self.assertNotContains(self._ficha(), "data-alumno-de-la-alerta")

    def test_recorrido_completo_revisar_y_volver_a_abrir_la_ficha(self):
        self.assertContains(self._ficha(), BOTON)

        respuesta = self.client.post(
            reverse("alerta_revisar", args=[self.alerta.pk]),
            data='{"nota": "Se llamó al apoderado"}', content_type="application/json",
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.json()["ok"])

        despues = self._ficha()
        self.assertContains(despues, "Funcionario 1")
        self.assertContains(despues, "Se llamó al apoderado")
        self.assertNotContains(despues, BOTON)
        self.assertNotContains(despues, "Pendiente de revisión")
        self.assertNotContains(despues, SCRIPT)

        repetida = self.client.post(
            reverse("alerta_revisar", args=[self.alerta.pk]), data="{}", content_type="application/json",
        )
        self.assertEqual(repetida.status_code, 409)
        self.assertEqual(repetida.json()["error"], "ya_revisada")

    def test_revisar_no_cierra_la_alerta(self):
        self.client.post(
            reverse("alerta_revisar", args=[self.alerta.pk]), data="{}", content_type="application/json",
        )
        self.alerta.refresh_from_db()
        self.assertTrue(self.alerta.revisada)
        self.assertIsNone(self.alerta.fecha_cierre)


@override_settings(STORAGES=STORAGES_TEST)
class FichaDelCursoTests(FichaBase):
    def _ficha(self, curso=None):
        respuesta = self.client.get(reverse("perfil_curso", args=[(curso or self.curso).pk]), {"tab": "alertas"})
        self.assertEqual(respuesta.status_code, 200)
        return respuesta

    def _alumno_con_alerta(self, numero, **campos):
        alumno = self._alumno(numero)
        self._matricula(alumno, self.curso)
        EstadoAlumno.objects.create(alumno=alumno, periodo=self.periodo, estado=self.bajo, porcentaje_asistencia=70)
        return alumno, self._alerta(alumno, **campos)

    def test_ofrece_revisar_y_nombra_al_alumno_con_link_a_su_ficha(self):
        respuesta = self._ficha()
        self.assertContains(respuesta, BOTON)
        self.assertContains(respuesta, SCRIPT)
        self.assertContains(respuesta, "Alumno 1")
        self.assertContains(respuesta, f'data-alumno-de-la-alerta="{self.alumno.pk}"')
        self.assertContains(respuesta, reverse("perfil_alumno", args=[self.alumno.pk]) + "?tab=alertas&next=")

    def test_cada_fila_nombra_a_su_alumno_y_cada_alerta_tiene_su_boton(self):
        otro, alerta_otro = self._alumno_con_alerta(2)
        respuesta = self._ficha()
        contenido = respuesta.content.decode()
        self.assertEqual(contenido.count(BOTON), 2)
        self.assertContains(respuesta, f'data-alumno-de-la-alerta="{otro.pk}"')
        self.assertContains(respuesta, reverse("alerta_revisar", args=[alerta_otro.pk]))
        self.assertContains(respuesta, reverse("alerta_revisar", args=[self.alerta.pk]))

    def test_alerta_cerrada_ya_no_dice_pendiente_de_revision(self):
        self._cerrar(motivo="recuperado")
        respuesta = self._ficha()
        self.assertContains(respuesta, "Cerrada · Recuperado")
        self.assertNotContains(respuesta, "Pendiente de revisión")
        self.assertNotContains(respuesta, BOTON)
        self.assertNotContains(respuesta, SCRIPT)

    def test_alerta_revisada_muestra_quien_y_la_nota(self):
        self._revisar(nota="Citación al apoderado")
        respuesta = self._ficha()
        self.assertContains(respuesta, "Funcionario 1")
        self.assertContains(respuesta, "Citación al apoderado")
        self.assertNotContains(respuesta, BOTON)

    def test_sin_sesion_la_ficha_del_curso_redirige_al_login(self):
        self.client.logout()
        ruta = reverse("perfil_curso", args=[self.curso.pk])
        respuesta = self.client.get(ruta, {"tab": "alertas"})
        self.assertRedirects(
            respuesta,
            f"/?next={ruta}%3Ftab%3Dalertas",
            fetch_redirect_response=False,
        )

    def test_funcionario_de_otro_curso_no_abre_la_ficha(self):
        otro = self._funcionario(2, self.rol_seleccionados)
        FuncionarioCurso.objects.create(funcionario=otro, curso=self.otro_curso)
        autenticar_funcionario(self.client, otro)
        respuesta = self.client.get(reverse("perfil_curso", args=[self.curso.pk]), {"tab": "alertas"})
        self.assertRedirects(respuesta, reverse("cursos"))

    def test_curso_sin_alertas_muestra_el_texto_vacio(self):
        FuncionarioCurso.objects.create(funcionario=self.revisor, curso=self.otro_curso)
        respuesta = self._ficha(self.otro_curso)
        self.assertContains(respuesta, "No hay alertas registradas.")

    def test_revisar_desde_la_ficha_del_curso_y_volver_a_abrirla(self):
        otro, alerta_otro = self._alumno_con_alerta(2)
        respuesta = self.client.post(
            reverse("alerta_revisar", args=[alerta_otro.pk]),
            data='{"nota": "Hablado con el profesor jefe"}', content_type="application/json",
        )
        self.assertEqual(respuesta.status_code, 200)
        despues = self._ficha()
        self.assertEqual(despues.content.decode().count(BOTON), 1)
        self.assertContains(despues, "Hablado con el profesor jefe")

    def test_las_consultas_no_crecen_con_el_numero_de_alumnos(self):
        """Permiso y alcance se consultan una vez: cada alerta pendiente suma pocas consultas, siempre las mismas."""
        def consultas():
            with CaptureQueriesContext(connection) as capturadas:
                self._ficha()
            return len(capturadas)

        for numero in range(2, 5):
            self._alumno_con_alerta(numero)
        con_cuatro = consultas()
        for numero in range(5, 9):
            self._alumno_con_alerta(numero)
        con_ocho = consultas()
        # Cuatro alertas más: cada una cuesta a lo sumo la búsqueda de su matrícula (2 consultas), nunca el permiso ni el alcance.
        self.assertLessEqual(con_ocho - con_cuatro, 4 * 2)


class IndependenciaTests(TestCase):
    """Lo nuevo no importa de monitoreo ni de asistencia, ni nombra roles o estados."""

    def _codigos(self):
        return {
            "services/ficha_alertas": Path(ficha_alertas.__file__).read_text(encoding="utf-8"),
            "templatetags/ficha_alertas": Path(tag_ficha_alertas.__file__).read_text(encoding="utf-8"),
        }

    def test_no_importan_de_monitoreo_ni_asistencia(self):
        for modulo, codigo in self._codigos().items():
            for app in ("monitoreo", "asistencia"):
                with self.subTest(modulo=modulo, app=app):
                    self.assertIsNone(re.search(rf"^\s*(from|import)\s+{app}\b", codigo, re.MULTILINE))

    def test_no_nombran_roles_ni_estados(self):
        for modulo, codigo in self._codigos().items():
            for nombre in (
                "asistente social", "trabajadora social", "rector", "inspector", "profesor jefe",
                "óptimo", "adecuado", "atención", "crítico",
            ):
                with self.subTest(modulo=modulo, nombre=nombre):
                    self.assertNotIn(nombre, codigo.lower())
