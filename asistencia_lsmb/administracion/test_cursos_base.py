"""Períodos académicos con los 12 cursos base (I a IV medio, A a C) y eliminación de cursos."""
import datetime
from io import StringIO

from django.contrib.messages import get_messages
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from academico.constantes import ESTADO_MATRICULA_VIGENTE
from academico.models import Alumno, Curso, EstadoMatricula, Matricula, PeriodoAcademico
from academico.services import periodos
from administracion.forms import CursoForm, MatriculaForm
from alertas.models import Funcionario, FuncionarioCurso, Notificacion, NotificacionCurso, RolPermiso
from asistencia.models import Paso_Lista
from inicio.test_utils import crear_funcionario_autenticado

ESPERADOS = {(nivel, grupo) for nivel in (1, 2, 3, 4) for grupo in ("A", "B", "C")}


def cursos_de(periodo):
    return {(curso.nivel, curso.grupo) for curso in Curso.objects.filter(periodo=periodo)}


def mensajes(respuesta):
    return [str(m) for m in get_messages(respuesta.wsgi_request)]


class ServicioTests(TestCase):
    def test_los_cursos_base_son_doce(self):
        self.assertEqual(len(periodos.NIVELES_BASE) * len(periodos.GRUPOS_BASE), 12)

    def test_crear_cursos_base_crea_los_doce_sin_profesor_jefe(self):
        periodo = PeriodoAcademico.objects.create(
            anio=2031, fecha_inicio=datetime.date(2031, 3, 1), fecha_fin=datetime.date(2031, 12, 31),
        )
        self.assertEqual(periodos.crear_cursos_base(periodo), 12)
        self.assertEqual(cursos_de(periodo), ESPERADOS)
        self.assertFalse(Curso.objects.filter(periodo=periodo, profesor_jefe__isnull=False).exists())

    def test_crear_cursos_base_es_idempotente_y_solo_agrega_los_que_faltan(self):
        periodo = PeriodoAcademico.objects.create(
            anio=2031, fecha_inicio=datetime.date(2031, 3, 1), fecha_fin=datetime.date(2031, 12, 31),
        )
        Curso.objects.create(periodo=periodo, nivel=2, grupo="B")
        self.assertEqual(periodos.crear_cursos_base(periodo), 11)
        self.assertEqual(periodos.crear_cursos_base(periodo), 0)
        self.assertEqual(Curso.objects.filter(periodo=periodo).count(), 12)

    def test_asegurar_periodo_nuevo_lo_crea_con_fechas_y_cursos(self):
        periodo, creado = periodos.asegurar_periodo(2032)
        self.assertTrue(creado)
        self.assertEqual((periodo.anio, periodo.fecha_inicio, periodo.fecha_fin),
                         (2032, datetime.date(2032, 3, 1), datetime.date(2032, 12, 31)))
        self.assertEqual(cursos_de(periodo), ESPERADOS)

    def test_asegurar_periodo_existente_no_se_toca(self):
        periodo = PeriodoAcademico.objects.create(
            anio=2032, fecha_inicio=datetime.date(2032, 4, 5), fecha_fin=datetime.date(2032, 11, 30),
        )
        Curso.objects.create(periodo=periodo, nivel=1, grupo="A")
        resultado, creado = periodos.asegurar_periodo(2032)
        self.assertFalse(creado)
        self.assertEqual(resultado.pk, periodo.pk)
        self.assertEqual(resultado.fecha_inicio, datetime.date(2032, 4, 5))
        self.assertEqual(cursos_de(periodo), {(1, "A")})

    def test_un_curso_quitado_no_se_vuelve_a_crear(self):
        periodo, _ = periodos.asegurar_periodo(2032)
        Curso.objects.get(periodo=periodo, nivel=4, grupo="C").delete()
        periodos.asegurar_periodo(2032)
        self.assertEqual(Curso.objects.filter(periodo=periodo).count(), 11)

    def test_si_falla_la_creacion_de_cursos_no_queda_el_periodo_a_medias(self):
        from unittest import mock
        with mock.patch.object(periodos, "crear_cursos_base", side_effect=RuntimeError("falla")):
            with self.assertRaises(RuntimeError):
                periodos.asegurar_periodo(2033)
        self.assertFalse(PeriodoAcademico.objects.filter(anio=2033).exists())


class ComandoTests(TestCase):
    def ejecutar(self):
        salida = StringIO()
        call_command("asegurar_periodo_actual", stdout=salida)
        return salida.getvalue()

    def test_crea_el_periodo_del_anio_actual_con_los_doce_cursos(self):
        self.assertIn("creado con 12 cursos", self.ejecutar())
        periodo = PeriodoAcademico.objects.get(anio=timezone.localdate().year)
        self.assertEqual(cursos_de(periodo), ESPERADOS)

    def test_ejecutarlo_otra_vez_no_duplica_ni_recrea_cursos_quitados(self):
        self.ejecutar()
        periodo = PeriodoAcademico.objects.get(anio=timezone.localdate().year)
        Curso.objects.get(periodo=periodo, nivel=1, grupo="A").delete()
        self.assertIn("ya existe", self.ejecutar())
        self.assertEqual(PeriodoAcademico.objects.count(), 1)
        self.assertEqual(Curso.objects.filter(periodo=periodo).count(), 11)

    def test_el_entrypoint_lo_ejecuta_despues_de_asegurar_la_cuenta_de_administracion(self):
        from pathlib import Path
        from django.conf import settings
        texto = (Path(settings.BASE_DIR) / "entrypoint.sh").read_text(encoding="utf-8")
        self.assertIn("manage.py asegurar_periodo_actual", texto)
        self.assertLess(texto.index("asegurar_admin_sistema"), texto.index("asegurar_periodo_actual"))
        self.assertNotIn("\r", texto)


class CreacionDesdeLaAplicacionTests(TestCase):
    def setUp(self):
        self.sesion = crear_funcionario_autenticado(self.client, permisos=("cargar_datos",))
        self.anio = timezone.localdate().year

    def test_abrir_administracion_crea_el_periodo_del_anio_con_los_doce_cursos(self):
        self.assertFalse(PeriodoAcademico.objects.exists())
        self.assertEqual(self.client.get(reverse("administracion")).status_code, 200)
        periodo = PeriodoAcademico.objects.get(anio=self.anio)
        self.assertEqual(cursos_de(periodo), ESPERADOS)

    def test_abrir_administracion_varias_veces_no_duplica_ni_recrea(self):
        self.client.get(reverse("administracion"))
        periodo = PeriodoAcademico.objects.get(anio=self.anio)
        Curso.objects.get(periodo=periodo, nivel=3, grupo="B").delete()
        self.client.get(reverse("administracion"))
        self.assertEqual(Curso.objects.filter(periodo=periodo).count(), 11)

    def test_los_formularios_de_curso_y_matricula_crean_el_periodo_con_cursos(self):
        for formulario in (CursoForm, MatriculaForm):
            with self.subTest(formulario=formulario.__name__):
                PeriodoAcademico.objects.all().delete()
                formulario()
                periodo = PeriodoAcademico.objects.get(anio=self.anio)
                self.assertEqual(cursos_de(periodo), ESPERADOS)

    def test_crear_un_periodo_desde_el_formulario_crea_los_doce_cursos_sin_profesor_jefe(self):
        respuesta = self.client.post(reverse("crear_periodo"), {
            "anio": 2040, "fecha_inicio": "2040-03-01", "fecha_fin": "2040-12-31",
        })
        self.assertEqual(respuesta.status_code, 302)
        periodo = PeriodoAcademico.objects.get(anio=2040)
        self.assertEqual(cursos_de(periodo), ESPERADOS)
        self.assertFalse(Curso.objects.filter(periodo=periodo, profesor_jefe__isnull=False).exists())
        self.assertTrue(any("12 cursos" in texto for texto in mensajes(respuesta)))

    def test_un_periodo_invalido_no_crea_cursos(self):
        PeriodoAcademico.objects.create(
            anio=2040, fecha_inicio=datetime.date(2040, 3, 1), fecha_fin=datetime.date(2040, 12, 31),
        )
        respuesta = self.client.post(reverse("crear_periodo"), {
            "anio": 2040, "fecha_inicio": "2040-03-01", "fecha_fin": "2040-12-31",
        })
        self.assertEqual(respuesta.status_code, 200)  # el año ya existe: el formulario se vuelve a mostrar
        self.assertEqual(PeriodoAcademico.objects.filter(anio=2040).count(), 1)
        self.assertEqual(Curso.objects.count(), 0)

    def test_editar_un_periodo_no_agrega_cursos(self):
        periodo = PeriodoAcademico.objects.create(
            anio=2041, fecha_inicio=datetime.date(2041, 3, 1), fecha_fin=datetime.date(2041, 12, 31),
        )
        respuesta = self.client.post(reverse("editar_periodo", args=[periodo.pk]), {
            "anio": 2041, "fecha_inicio": "2041-03-10", "fecha_fin": "2041-12-20",
        })
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(Curso.objects.filter(periodo=periodo).count(), 0)

    def test_se_pueden_agregar_otros_cursos_como_siempre(self):
        periodo, _ = periodos.asegurar_periodo(self.anio)
        respuesta = self.client.post(reverse("crear_curso_admin"), {
            "periodo": periodo.pk, "nivel": 1, "grupo": "D", "profesor_jefe": "",
        })
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(Curso.objects.filter(periodo=periodo).count(), 13)

    def test_no_se_puede_repetir_un_curso_base(self):
        periodo, _ = periodos.asegurar_periodo(self.anio)
        respuesta = self.client.post(reverse("crear_curso_admin"), {
            "periodo": periodo.pk, "nivel": 1, "grupo": "A", "profesor_jefe": "",
        })
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(Curso.objects.filter(periodo=periodo).count(), 12)


class EliminarCursoTests(TestCase):
    def setUp(self):
        self.sesion = crear_funcionario_autenticado(self.client, permisos=("cargar_datos",))
        self.periodo, _ = periodos.asegurar_periodo(timezone.localdate().year)
        self.curso = Curso.objects.get(periodo=self.periodo, nivel=2, grupo="B")
        self.url = reverse("eliminar_curso", args=[self.curso.pk])

    def _matricular(self, curso=None):
        estado, _ = EstadoMatricula.objects.get_or_create(nombre=ESTADO_MATRICULA_VIGENTE)
        alumno = Alumno.objects.create(nombre="Alumno de prueba", rut="12345678-5")
        return Matricula.objects.create(
            alumno=alumno, curso=curso or self.curso, periodo=self.periodo,
            estado_matricula=estado, fecha_matricula=self.periodo.fecha_inicio,
        )

    def test_elimina_un_curso_sin_datos(self):
        respuesta = self.client.post(self.url)
        self.assertRedirects(respuesta, "/administracion/?tab=cursos", fetch_redirect_response=False)
        self.assertFalse(Curso.objects.filter(pk=self.curso.pk).exists())
        self.assertEqual(Curso.objects.filter(periodo=self.periodo).count(), 11)
        self.assertTrue(any("eliminado" in texto for texto in mensajes(respuesta)))

    def test_no_elimina_un_curso_con_alumnos_matriculados(self):
        self._matricular()
        respuesta = self.client.post(self.url)
        self.assertTrue(Curso.objects.filter(pk=self.curso.pk).exists())
        self.assertEqual(Matricula.objects.count(), 1)
        self.assertTrue(any("1 alumno(s) matriculado(s)" in texto for texto in mensajes(respuesta)))

    def test_no_elimina_un_curso_con_pases_de_lista(self):
        Paso_Lista.objects.create(curso=self.curso, funcionario=self.sesion, fecha=self.periodo.fecha_inicio)
        respuesta = self.client.post(self.url)
        self.assertTrue(Curso.objects.filter(pk=self.curso.pk).exists())
        self.assertTrue(any("pases de lista" in texto for texto in mensajes(respuesta)))

    def test_no_elimina_un_curso_con_notificaciones_enviadas(self):
        notificacion = Notificacion.objects.create(
            funcionario=self.sesion, canal="email", fecha_envio=timezone.now(),
        )
        NotificacionCurso.objects.create(notificacion=notificacion, curso=self.curso)
        respuesta = self.client.post(self.url)
        self.assertTrue(Curso.objects.filter(pk=self.curso.pk).exists())
        self.assertTrue(any("notificaciones" in texto for texto in mensajes(respuesta)))

    def test_al_eliminar_se_van_las_asignaciones_de_funcionarios_pero_no_los_funcionarios(self):
        FuncionarioCurso.objects.create(funcionario=self.sesion, curso=self.curso)
        self.client.post(self.url)
        self.assertFalse(FuncionarioCurso.objects.exists())
        self.assertTrue(Funcionario.objects.filter(pk=self.sesion.pk).exists())

    def test_eliminar_un_curso_no_toca_los_otros_ni_sus_alumnos(self):
        otro = Curso.objects.get(periodo=self.periodo, nivel=1, grupo="A")
        self._matricular(otro)
        self.client.post(self.url)
        self.assertEqual(Matricula.objects.filter(curso=otro).count(), 1)
        self.assertEqual(Alumno.objects.count(), 1)

    def test_solo_acepta_post(self):
        for metodo in ("get", "put", "delete"):
            with self.subTest(metodo=metodo):
                self.assertEqual(getattr(self.client, metodo)(self.url).status_code, 405)
        self.assertTrue(Curso.objects.filter(pk=self.curso.pk).exists())

    def test_un_curso_que_no_existe_da_404(self):
        self.assertEqual(self.client.post(reverse("eliminar_curso", args=[999999])).status_code, 404)

    def test_sin_el_permiso_cargar_datos_no_elimina(self):
        RolPermiso.objects.all().delete()
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.assertTrue(Curso.objects.filter(pk=self.curso.pk).exists())


class PestanaCursosTests(TestCase):
    def setUp(self):
        crear_funcionario_autenticado(self.client, permisos=("cargar_datos",))
        self.periodo, _ = periodos.asegurar_periodo(timezone.localdate().year)

    def test_la_pestana_lista_los_doce_cursos_con_boton_eliminar(self):
        respuesta = self.client.get(reverse("administracion"))
        self.assertEqual(Curso.objects.filter(periodo=self.periodo).count(), 12)
        for curso in Curso.objects.filter(periodo=self.periodo):
            self.assertContains(respuesta, f'action="{reverse("eliminar_curso", args=[curso.pk])}"')

    def test_un_curso_con_alumnos_no_muestra_el_boton_y_dice_cuantos(self):
        curso = Curso.objects.get(periodo=self.periodo, nivel=3, grupo="C")
        estado, _ = EstadoMatricula.objects.get_or_create(nombre=ESTADO_MATRICULA_VIGENTE)
        for numero in (1, 2):
            alumno = Alumno.objects.create(nombre=f"Alumno {numero}", rut=f"1234567{numero}-{numero}")
            Matricula.objects.create(
                alumno=alumno, curso=curso, periodo=self.periodo,
                estado_matricula=estado, fecha_matricula=self.periodo.fecha_inicio,
            )
        respuesta = self.client.get(reverse("administracion"))
        self.assertNotContains(respuesta, f'action="{reverse("eliminar_curso", args=[curso.pk])}"')
        self.assertContains(respuesta, "2 alumnos")

    def test_el_enlace_con_tab_cursos_abre_esa_pestana(self):
        respuesta = self.client.get(reverse("administracion") + "?tab=cursos")
        self.assertContains(respuesta, "tab: 'cursos'")
