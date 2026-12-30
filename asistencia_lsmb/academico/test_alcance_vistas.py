"""Alcance por curso en Estudiantes, Cursos y sus fichas: cada sesión ve y abre solo lo de su alcance.

Un profesor jefe ve únicamente los cursos que dirige (o tiene asignados). Fuera de su alcance las listas no incluyen
a nadie; los perfiles vuelven al listado correspondiente con un aviso. El rol «todos» sigue viendo todo.
"""
import datetime

from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from academico.models import Alumno, Curso, EstadoMatricula, Matricula, PeriodoAcademico
from alertas.models import Cargo, Cuenta, Funcionario, FuncionarioCurso, Permiso, Rol, RolPermiso
from alertas.services import ver_como
from inicio.test_utils import autenticar_funcionario

HOY = timezone.localdate()
STORAGES_SIN_MANIFIESTO = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=STORAGES_SIN_MANIFIESTO)
class BaseVistasConAlcance(TestCase):
    def setUp(self):
        self.periodo = PeriodoAcademico.objects.create(
            anio=HOY.year, fecha_inicio=datetime.date(HOY.year, 3, 1), fecha_fin=datetime.date(HOY.year, 12, 31),
        )
        self.curso_a = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="A")
        self.curso_b = Curso.objects.create(periodo=self.periodo, nivel=2, grupo="B")
        self.curso_c = Curso.objects.create(periodo=self.periodo, nivel=3, grupo="C")
        self.vigente = EstadoMatricula.objects.get_or_create(nombre="vigente")[0]
        self.cargo = Cargo.objects.create(nombre="Cargo de las pruebas de alcance en vistas")
        self.rol_todos = Rol.objects.create(nombre="Rol todos (vistas)", alcance=Rol.ALCANCE_TODOS)
        self.rol_seleccionados = Rol.objects.create(nombre="Rol seleccionados (vistas)", alcance=Rol.ALCANCE_SELECCIONADOS)
        self._n = 0

        self.propio = self.alumno("Zeta Propio", self.curso_a)
        self.ajeno = self.alumno("Omega Ajeno", self.curso_b)
        ayer = HOY - datetime.timedelta(days=1)
        self.retirado = self.alumno("Sigma Retirado", self.curso_a, termino=ayer)
        self.trasladado = self.alumno("Tau Trasladado", self.curso_a, termino=ayer)
        self.matricular(self.trasladado, self.curso_b)
        self.sin_matricula = self.alumno("Psi SinMatricula")

        self.jefe_a = self.funcionario(self.rol_seleccionados)
        self.curso_a.profesor_jefe = self.jefe_a
        self.curso_a.save()
        self.jefe_b = self.funcionario(self.rol_seleccionados)
        self.curso_b.profesor_jefe = self.jefe_b
        self.curso_b.save()
        self.sin_curso = self.funcionario(self.rol_seleccionados)
        self.asignado_b = self.funcionario(self.rol_seleccionados)
        FuncionarioCurso.objects.create(funcionario=self.asignado_b, curso=self.curso_b)
        self.todos = self.funcionario(self.rol_todos)

    def funcionario(self, rol):
        self._n += 1
        funcionario = Funcionario.objects.create(
            cargo=self.cargo, rut=f"{self._n}3000000-{self._n}", nombre=f"Funcionario vistas {self._n}",
            email=f"vistas{self._n}@liceo.cl",
        )
        Cuenta.objects.create(funcionario=funcionario, rol=rol)
        return funcionario

    def alumno(self, nombre, curso=None, termino=None):
        self._n += 1
        alumno = Alumno.objects.create(rut=f"{self._n}4000000-{self._n}", nombre=nombre)
        if curso is not None:
            self.matricular(alumno, curso, termino=termino)
        return alumno

    def matricular(self, alumno, curso, termino=None):
        return Matricula.objects.create(
            alumno=alumno, curso=curso, periodo=self.periodo, estado_matricula=self.vigente,
            fecha_matricula=datetime.date(HOY.year, 3, 2), fecha_termino=termino,
        )

    def cliente(self, funcionario):
        cliente = Client()
        autenticar_funcionario(cliente, funcionario)
        return cliente

    def nombres_en(self, funcionario, url_nombre, *args):
        respuesta = self.cliente(funcionario).get(reverse(url_nombre, args=args))
        self.assertEqual(respuesta.status_code, 200)
        return respuesta, respuesta.content.decode()


class EstudiantesConAlcanceTests(BaseVistasConAlcance):
    def visibles(self, funcionario):
        respuesta, html = self.nombres_en(funcionario, "alumnos")
        return {
            alumno.nombre for alumno in (self.propio, self.ajeno, self.retirado, self.trasladado, self.sin_matricula)
            if alumno.nombre in html
        }, respuesta

    def test_el_profesor_jefe_ve_solo_a_los_alumnos_activos_de_su_curso(self):
        nombres, respuesta = self.visibles(self.jefe_a)
        self.assertEqual(nombres, {"Zeta Propio"})
        self.assertEqual([a.pk for a in respuesta.context["page_obj"]], [self.propio.pk])

    def test_los_indicadores_se_calculan_solo_sobre_su_alcance(self):
        respuesta, _ = self.nombres_en(self.jefe_a, "alumnos")
        self.assertEqual(respuesta.context["total"], "1 Estudiantes")
        respuesta, _ = self.nombres_en(self.jefe_b, "alumnos")
        self.assertEqual(respuesta.context["total"], "2 Estudiantes")  # Omega y el trasladado Tau

    def test_el_alumno_trasladado_se_ve_en_su_curso_actual_y_no_en_el_anterior(self):
        self.assertNotIn("Tau Trasladado", self.visibles(self.jefe_a)[0])
        self.assertEqual(self.visibles(self.jefe_b)[0], {"Omega Ajeno", "Tau Trasladado"})

    def test_un_curso_asignado_sin_ser_jefe_tambien_se_ve(self):
        self.assertEqual(self.visibles(self.asignado_b)[0], {"Omega Ajeno", "Tau Trasladado"})

    def test_sin_cursos_la_lista_esta_vacia_sin_error(self):
        nombres, respuesta = self.visibles(self.sin_curso)
        self.assertEqual(nombres, set())
        self.assertEqual(respuesta.context["total"], "0 Estudiantes")

    def test_el_rol_todos_sigue_viendo_a_todos(self):
        nombres, _ = self.visibles(self.todos)
        self.assertEqual(
            nombres, {"Zeta Propio", "Omega Ajeno", "Sigma Retirado", "Tau Trasladado", "Psi SinMatricula"},
        )

    def test_buscar_no_amplia_el_alcance(self):
        cliente = self.cliente(self.jefe_a)
        for consulta in ("Omega", self.ajeno.rut, "B"):
            with self.subTest(consulta=consulta):
                html = cliente.get(reverse("alumnos"), {"q": consulta}).content.decode()
                self.assertNotIn("Omega Ajeno", html)


class CursosConAlcanceTests(BaseVistasConAlcance):
    def cursos_de(self, funcionario):
        respuesta, _ = self.nombres_en(funcionario, "cursos")
        return {curso.pk for curso in respuesta.context["page_obj"]}, respuesta

    def test_el_profesor_jefe_ve_solo_su_curso(self):
        pks, respuesta = self.cursos_de(self.jefe_a)
        self.assertEqual(pks, {self.curso_a.pk})
        self.assertEqual(respuesta.context["total"], "1 Cursos")

    def test_curso_asignado_y_curso_dirigido(self):
        self.assertEqual(self.cursos_de(self.jefe_b)[0], {self.curso_b.pk})
        self.assertEqual(self.cursos_de(self.asignado_b)[0], {self.curso_b.pk})

    def test_sin_cursos_la_lista_esta_vacia_sin_error(self):
        pks, respuesta = self.cursos_de(self.sin_curso)
        self.assertEqual(pks, set())
        self.assertEqual(respuesta.context["total"], "0 Cursos")

    def test_el_rol_todos_ve_todos_los_cursos(self):
        pks, respuesta = self.cursos_de(self.todos)
        self.assertEqual(pks, {self.curso_a.pk, self.curso_b.pk, self.curso_c.pk})
        self.assertEqual(respuesta.context["total"], "3 Cursos")

    def test_quitar_la_jefatura_quita_el_curso(self):
        self.curso_a.profesor_jefe = None
        self.curso_a.save()
        self.assertEqual(self.cursos_de(self.jefe_a)[0], set())

    def test_buscar_no_amplia_el_alcance(self):
        respuesta = self.cliente(self.jefe_a).get(reverse("cursos"), {"q": "II medio B"})
        self.assertEqual(list(respuesta.context["page_obj"]), [])


class FichaDeCursoConAlcanceTests(BaseVistasConAlcance):
    def status(self, funcionario, curso):
        return self.cliente(funcionario).get(reverse("perfil_curso", args=[curso.pk])).status_code

    def test_el_jefe_abre_su_curso_y_no_el_ajeno(self):
        self.assertEqual(self.status(self.jefe_a, self.curso_a), 200)
        self.assertEqual(self.status(self.jefe_a, self.curso_b), 302)
        self.assertEqual(self.status(self.jefe_a, self.curso_c), 302)

    def test_curso_ajeno_redirige_al_listado_con_mensaje(self):
        ruta = reverse("perfil_curso", args=[self.curso_b.pk])
        respuesta = self.cliente(self.jefe_a).get(ruta, follow=True)
        self.assertRedirects(respuesta, reverse("cursos"))
        self.assertContains(respuesta, "No tienes acceso a este curso.")

    def test_curso_asignado(self):
        self.assertEqual(self.status(self.asignado_b, self.curso_b), 200)
        self.assertEqual(self.status(self.asignado_b, self.curso_a), 302)

    def test_sin_cursos_no_abre_ninguno(self):
        self.assertEqual(self.status(self.sin_curso, self.curso_a), 302)

    def test_el_rol_todos_abre_cualquiera(self):
        for curso in (self.curso_a, self.curso_b, self.curso_c):
            self.assertEqual(self.status(self.todos, curso), 200)

    def test_las_pestanas_tampoco_filtran_el_alcance(self):
        cliente = self.cliente(self.jefe_a)
        for tab in ("informacion", "asistencia", "justificaciones", "alertas", "historial", "estudiantes"):
            with self.subTest(tab=tab):
                self.assertEqual(cliente.get(reverse("perfil_curso", args=[self.curso_b.pk]), {"tab": tab}).status_code, 302)

    def test_un_curso_inexistente_conserva_el_404(self):
        self.assertEqual(self.cliente(self.jefe_a).get(reverse("perfil_curso", args=[999999])).status_code, 404)


class FichaDeAlumnoConAlcanceTests(BaseVistasConAlcance):
    def status(self, funcionario, alumno):
        return self.cliente(funcionario).get(reverse("perfil_alumno", args=[alumno.pk])).status_code

    def test_el_jefe_abre_a_sus_alumnos_y_no_a_los_ajenos(self):
        self.assertEqual(self.status(self.jefe_a, self.propio), 200)
        self.assertEqual(self.status(self.jefe_a, self.ajeno), 302)

    def test_alumno_ajeno_redirige_al_listado_con_mensaje(self):
        ruta = reverse("perfil_alumno", args=[self.ajeno.pk])
        respuesta = self.cliente(self.jefe_a).get(ruta, follow=True)
        self.assertRedirects(respuesta, reverse("alumnos"))
        self.assertContains(respuesta, "No tienes acceso a la ficha de este alumno.")

    def test_alumno_inexistente_conserva_el_404(self):
        respuesta = self.cliente(self.jefe_a).get(reverse("perfil_alumno", args=[999999]))
        self.assertEqual(respuesta.status_code, 404)

    def test_el_alumno_que_dejo_el_curso_se_abre_igual_que_en_alertas(self):
        self.assertEqual(self.status(self.jefe_a, self.retirado), 200)

    def test_el_alumno_trasladado_solo_lo_abre_su_curso_actual(self):
        self.assertEqual(self.status(self.jefe_a, self.trasladado), 302)
        self.assertEqual(self.status(self.jefe_b, self.trasladado), 200)

    def test_sin_matricula_no_lo_abre_un_profesor(self):
        self.assertEqual(self.status(self.jefe_a, self.sin_matricula), 302)
        self.assertEqual(self.status(self.sin_curso, self.propio), 302)

    def test_el_rol_todos_abre_a_cualquiera(self):
        for alumno in (self.propio, self.ajeno, self.trasladado):
            self.assertEqual(self.status(self.todos, alumno), 200)

    def test_las_pestanas_tampoco_filtran_el_alcance(self):
        cliente = self.cliente(self.jefe_a)
        for tab in ("informacion", "asistencia", "justificaciones", "alertas", "historial"):
            with self.subTest(tab=tab):
                self.assertEqual(cliente.get(reverse("perfil_alumno", args=[self.ajeno.pk]), {"tab": tab}).status_code, 302)


class VerComoConAlcanceTests(BaseVistasConAlcance):
    """«Ver como» usa el mismo código: simular un profesor con un curso elegido muestra solo ese curso."""

    def setUp(self):
        super().setUp()
        permiso, _ = Permiso.objects.get_or_create(
            codigo=ver_como.PERMISO_VER_COMO, defaults={"nombre": "Ver como otro rol"},
        )
        RolPermiso.objects.create(rol=self.rol_todos, permiso=permiso)

    def simular(self, curso):
        cliente = self.cliente(self.todos)
        sesion = cliente.session
        sesion[ver_como.CLAVE_SESION] = {"rol_id": self.rol_seleccionados.pk, "cursos": [curso.pk]}
        sesion.save()
        return cliente

    def test_simulando_un_profesor_se_ve_solo_el_curso_elegido(self):
        cliente = self.simular(self.curso_a)
        html = cliente.get(reverse("alumnos")).content.decode()
        self.assertIn("Zeta Propio", html)
        self.assertNotIn("Omega Ajeno", html)
        self.assertEqual(cliente.get(reverse("perfil_curso", args=[self.curso_a.pk])).status_code, 200)
        self.assertEqual(cliente.get(reverse("perfil_curso", args=[self.curso_b.pk])).status_code, 302)
        self.assertEqual(cliente.get(reverse("perfil_alumno", args=[self.ajeno.pk])).status_code, 302)
        respuesta = cliente.get(reverse("cursos"))
        self.assertEqual({curso.pk for curso in respuesta.context["page_obj"]}, {self.curso_a.pk})
