"""AlcanceSesion: qué cursos y alumnos ve (y qué puede hacer) la sesión de una solicitud."""
import datetime

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.http import Http404
from django.test import RequestFactory, TestCase

from academico.models import Alumno, Curso, EstadoMatricula, Matricula, PeriodoAcademico
from alertas.models import Cargo, Cuenta, Funcionario, FuncionarioCurso, Permiso, Rol, RolPermiso
from alertas.services.alcance_sesion import AlcanceSesion, alcance_de_sesion, alcance_o_denegar
from inicio.test_utils import usuario_para_funcionario

CODIGO = "permiso_de_prueba_alcance_sesion"
HOY = datetime.date(2026, 6, 15)


class BaseAlcanceSesion(TestCase):
    def setUp(self):
        self.periodo = PeriodoAcademico.objects.create(
            anio=2026, fecha_inicio=datetime.date(2026, 3, 1), fecha_fin=datetime.date(2026, 12, 31),
        )
        self.otro_periodo = PeriodoAcademico.objects.create(
            anio=2025, fecha_inicio=datetime.date(2025, 3, 1), fecha_fin=datetime.date(2025, 12, 31),
        )
        self.cursos = {
            (nivel, grupo): Curso.objects.create(periodo=self.periodo, nivel=nivel, grupo=grupo)
            for nivel in (1, 2) for grupo in ("A", "B")
        }
        self.curso_otro_periodo = Curso.objects.create(periodo=self.otro_periodo, nivel=1, grupo="A")
        self.cargo = Cargo.objects.create(nombre="Cargo de los tests de alcance de sesión")
        self.permiso = Permiso.objects.create(codigo=CODIGO, nombre="Permiso de prueba")
        self.rol_todos = Rol.objects.create(nombre="Rol amplio", alcance=Rol.ALCANCE_TODOS)
        self.rol_seleccionados = Rol.objects.create(nombre="Rol acotado", alcance=Rol.ALCANCE_SELECCIONADOS)
        RolPermiso.objects.create(rol=self.rol_todos, permiso=self.permiso)
        self.vigente = EstadoMatricula.objects.get_or_create(nombre="vigente")[0]
        self._n = 0

    def funcionario(self, rol=None, activo=True, cuenta_activa=True):
        self._n += 1
        funcionario = Funcionario.objects.create(
            cargo=self.cargo, rut=f"{self._n}1000000-{self._n}", nombre=f"Funcionario {self._n}",
            email=f"funcionario{self._n}@liceo.cl", activo=activo,
        )
        if rol is not None:
            Cuenta.objects.create(funcionario=funcionario, rol=rol, activo=cuenta_activa)
        return funcionario

    def alumno(self, curso=None, termino=None, periodo=None, matricula_desde=datetime.date(2026, 3, 2)):
        self._n += 1
        alumno = Alumno.objects.create(rut=f"{self._n}2000000-{self._n}", nombre=f"Alumno {self._n}")
        if curso is not None:
            self.matricular(alumno, curso, termino=termino, periodo=periodo, desde=matricula_desde)
        return alumno

    def matricular(self, alumno, curso, termino=None, periodo=None, desde=datetime.date(2026, 3, 2)):
        return Matricula.objects.create(
            alumno=alumno, curso=curso, periodo=periodo or curso.periodo, estado_matricula=self.vigente,
            fecha_matricula=desde, fecha_termino=termino,
        )

    def asignar(self, funcionario, *cursos):
        for curso in cursos:
            FuncionarioCurso.objects.create(funcionario=funcionario, curso=curso)

    def solicitud(self, usuario=None):
        request = RequestFactory().get("/")
        request.user = usuario if usuario is not None else AnonymousUser()
        return request


class AlcanceDeSesionTests(BaseAlcanceSesion):
    def test_sesion_de_un_funcionario_con_acceso(self):
        funcionario = self.funcionario(self.rol_todos)
        alcance = alcance_de_sesion(self.solicitud(usuario_para_funcionario(funcionario)))
        self.assertIsInstance(alcance, AlcanceSesion)
        self.assertEqual(alcance.funcionario, funcionario)

    def test_sin_sesion_no_hay_alcance(self):
        self.assertIsNone(alcance_de_sesion(self.solicitud()))

    def test_funcionario_inactivo_o_cuenta_inactiva_no_tienen_alcance(self):
        casos = {
            "funcionario inactivo": self.funcionario(self.rol_todos, activo=False),
            "cuenta inactiva": self.funcionario(self.rol_todos, cuenta_activa=False),
        }
        for nombre, funcionario in casos.items():
            with self.subTest(caso=nombre):
                self.assertIsNone(alcance_de_sesion(self.solicitud(usuario_para_funcionario(funcionario))))

    def test_usuario_sin_cuenta_no_tiene_alcance(self):
        from django.contrib.auth import get_user_model

        usuario = get_user_model().objects.create_user(username="sin-cuenta", password="x")
        self.assertIsNone(alcance_de_sesion(self.solicitud(usuario)))

    def test_alcance_o_denegar_responde_403_sin_acceso(self):
        with self.assertRaises(PermissionDenied):
            alcance_o_denegar(self.solicitud())

    def test_alcance_o_denegar_devuelve_el_alcance_con_acceso(self):
        funcionario = self.funcionario(self.rol_seleccionados)
        alcance = alcance_o_denegar(self.solicitud(usuario_para_funcionario(funcionario)))
        self.assertEqual(alcance.funcionario, funcionario)


class CursosYPermisosTests(BaseAlcanceSesion):
    def test_rol_todos_ve_todos_los_cursos_del_periodo(self):
        alcance = AlcanceSesion(self.funcionario(self.rol_todos))
        self.assertTrue(alcance.ve_todos())
        self.assertEqual(set(alcance.cursos(self.periodo)), set(self.cursos.values()))
        self.assertEqual(set(alcance.cursos(self.otro_periodo)), {self.curso_otro_periodo})

    def test_rol_seleccionados_ve_asignados_y_jefatura_sin_duplicar(self):
        funcionario = self.funcionario(self.rol_seleccionados)
        self.asignar(funcionario, self.cursos[(1, "A")], self.cursos[(2, "A")])
        jefe = self.cursos[(1, "A")]  # además de asignado, es su jefatura: no debe aparecer dos veces
        jefe.profesor_jefe = funcionario
        jefe.save()
        alcance = AlcanceSesion(funcionario)
        self.assertFalse(alcance.ve_todos())
        resultado = alcance.cursos(self.periodo)
        self.assertEqual(set(resultado), {self.cursos[(1, "A")], self.cursos[(2, "A")]})
        self.assertEqual(resultado.count(), 2)

    def test_sin_periodo_no_ve_cursos(self):
        for rol in (self.rol_todos, self.rol_seleccionados):
            with self.subTest(alcance=rol.alcance):
                alcance = AlcanceSesion(self.funcionario(rol))
                self.assertIsInstance(alcance.cursos(None), QuerySet)
                self.assertFalse(alcance.cursos(None).exists())

    def test_el_nombre_del_rol_no_da_alcance(self):
        rol = Rol.objects.create(nombre="Rector", alcance=Rol.ALCANCE_SELECCIONADOS)
        funcionario = self.funcionario(rol)
        self.asignar(funcionario, self.cursos[(2, "B")])
        alcance = AlcanceSesion(funcionario)
        self.assertFalse(alcance.ve_todos())
        self.assertEqual(set(alcance.cursos(self.periodo)), {self.cursos[(2, "B")]})

    def test_puede_consulta_el_permiso_del_rol(self):
        con_permiso = AlcanceSesion(self.funcionario(self.rol_todos))
        sin_permiso = AlcanceSesion(self.funcionario(self.rol_seleccionados))
        self.assertTrue(con_permiso.puede(CODIGO))
        self.assertFalse(sin_permiso.puede(CODIGO))
        self.assertFalse(con_permiso.puede("codigo_inexistente"))

    def test_sin_acceso_no_ve_nada_ni_puede_nada(self):
        for funcionario in (
            self.funcionario(self.rol_todos, activo=False),
            self.funcionario(self.rol_todos, cuenta_activa=False),
            self.funcionario(rol=None),
        ):
            with self.subTest(funcionario=funcionario.pk):
                alcance = AlcanceSesion(funcionario)
                self.assertFalse(alcance.ve_todos())
                self.assertFalse(alcance.puede(CODIGO))
                self.assertFalse(alcance.cursos(self.periodo).exists())
                self.assertFalse(alcance.alumnos(self.periodo, HOY).exists())


class AlumnosVisiblesTests(BaseAlcanceSesion):
    def setUp(self):
        super().setUp()
        self.profesor = self.funcionario(self.rol_seleccionados)
        self.curso_propio = self.cursos[(1, "A")]
        self.curso_ajeno = self.cursos[(1, "B")]
        self.curso_propio.profesor_jefe = self.profesor
        self.curso_propio.save()
        self.alcance = AlcanceSesion(self.profesor)

    def visibles(self, alcance=None, hoy=HOY):
        return set((alcance or self.alcance).alumnos(self.periodo, hoy))

    def test_ve_a_los_alumnos_con_matricula_activa_en_sus_cursos(self):
        propio = self.alumno(self.curso_propio)
        ajeno = self.alumno(self.curso_ajeno)
        self.assertEqual(self.visibles(), {propio})
        self.assertNotIn(ajeno, self.visibles())

    def test_ve_tambien_los_cursos_asignados_que_no_dirige(self):
        asignado = self.cursos[(2, "A")]
        self.asignar(self.profesor, asignado)
        propio = self.alumno(self.curso_propio)
        del_asignado = self.alumno(asignado)
        self.alumno(self.curso_ajeno)
        self.assertEqual(self.visibles(), {propio, del_asignado})

    def test_una_matricula_terminada_no_cuenta(self):
        terminada = self.alumno(self.curso_propio, termino=HOY - datetime.timedelta(days=1))
        self.assertNotIn(terminada, self.visibles())

    def test_la_matricula_que_termina_hoy_ya_no_es_activa_y_la_que_termina_manana_si(self):
        termina_hoy = self.alumno(self.curso_propio, termino=HOY)
        termina_manana = self.alumno(self.curso_propio, termino=HOY + datetime.timedelta(days=1))
        self.assertEqual(self.visibles(), {termina_manana})
        self.assertNotIn(termina_hoy, self.visibles())

    def test_el_alumno_que_se_fue_a_un_curso_ajeno_ya_no_se_ve(self):
        alumno = self.alumno(self.curso_propio, termino=datetime.date(2026, 5, 1))
        self.matricular(alumno, self.curso_ajeno, desde=datetime.date(2026, 5, 2))
        self.assertNotIn(alumno, self.visibles())

    def test_el_alumno_que_llego_desde_un_curso_ajeno_se_ve(self):
        alumno = self.alumno(self.curso_ajeno, termino=datetime.date(2026, 5, 1))
        self.matricular(alumno, self.curso_propio, desde=datetime.date(2026, 5, 2))
        self.assertIn(alumno, self.visibles())

    def test_otro_periodo_no_se_mezcla(self):
        self.asignar(self.profesor, self.curso_otro_periodo)
        del_otro_periodo = self.alumno(self.curso_otro_periodo)
        self.assertNotIn(del_otro_periodo, self.visibles())
        self.assertEqual(set(self.alcance.alumnos(self.otro_periodo, HOY)), {del_otro_periodo})

    def test_cuenta_la_matricula_del_periodo_consultado_igual_que_alertas(self):
        # Como curso_del_alumno_en_periodo: se filtra por el período de la matrícula, no solo por el del curso.
        alumno = self.alumno()
        self.matricular(alumno, self.curso_propio, periodo=self.otro_periodo)
        self.assertNotIn(alumno, self.visibles())

    def test_el_alumno_sin_matricula_solo_lo_ve_quien_ve_todos(self):
        sin_matricula = self.alumno()
        self.assertNotIn(sin_matricula, self.visibles())
        self.assertIn(sin_matricula, self.visibles(AlcanceSesion(self.funcionario(self.rol_todos))))

    def test_rol_todos_ve_a_todos_los_alumnos(self):
        alumnos = {self.alumno(self.curso_propio), self.alumno(self.curso_ajeno), self.alumno()}
        self.assertEqual(self.visibles(AlcanceSesion(self.funcionario(self.rol_todos))), alumnos)

    def test_profesor_sin_cursos_no_ve_alumnos(self):
        self.alumno(self.curso_propio)
        sin_cursos = AlcanceSesion(self.funcionario(self.rol_seleccionados))
        self.assertEqual(self.visibles(sin_cursos), set())

    def test_quitar_la_jefatura_quita_los_alumnos(self):
        alumno = self.alumno(self.curso_propio)
        self.assertIn(alumno, self.visibles())
        self.curso_propio.profesor_jefe = None
        self.curso_propio.save()
        self.assertNotIn(alumno, self.visibles())

    def test_sin_periodo_solo_ve_alumnos_quien_ve_todos(self):
        self.alumno(self.curso_propio)
        self.assertFalse(self.alcance.alumnos(None, HOY).exists())
        self.assertTrue(AlcanceSesion(self.funcionario(self.rol_todos)).alumnos(None, HOY).exists())

    def test_el_queryset_se_puede_seguir_filtrando_y_no_duplica(self):
        for _ in range(3):
            self.alumno(self.curso_propio)
        resultado = self.alcance.alumnos(self.periodo, HOY)
        self.assertIsInstance(resultado, QuerySet)
        self.assertEqual(resultado.count(), 3)
        self.assertEqual(resultado.filter(nombre__startswith="Alumno").order_by("nombre").count(), 3)


class FiltrosYConsultasPorObjetoTests(BaseAlcanceSesion):
    """filtrar_cursos/filtrar_alumnos para las listas, y ve_*/exigir_* para abrir un curso o una ficha."""

    def setUp(self):
        super().setUp()
        self.profesor = self.funcionario(self.rol_seleccionados)
        self.curso_propio = self.cursos[(1, "A")]
        self.curso_ajeno = self.cursos[(1, "B")]
        self.curso_propio.profesor_jefe = self.profesor
        self.curso_propio.save()
        self.alcance = AlcanceSesion(self.profesor)
        self.alcance_todos = AlcanceSesion(self.funcionario(self.rol_todos))

    def test_filtrar_cursos_deja_solo_los_del_alcance_y_conserva_el_queryset(self):
        base = Curso.objects.filter(periodo=self.periodo).order_by("nivel", "grupo")
        resultado = self.alcance.filtrar_cursos(base, self.periodo)
        self.assertIsInstance(resultado, QuerySet)
        self.assertEqual(list(resultado), [self.curso_propio])
        self.assertEqual(set(self.alcance_todos.filtrar_cursos(base, self.periodo)), set(self.cursos.values()))

    def test_filtrar_cursos_sin_periodo_no_deja_ninguno_salvo_para_todos(self):
        base = Curso.objects.all()
        self.assertFalse(self.alcance.filtrar_cursos(base, None).exists())
        self.assertTrue(self.alcance_todos.filtrar_cursos(base, None).exists())

    def test_filtrar_alumnos_deja_solo_los_visibles(self):
        propio = self.alumno(self.curso_propio)
        ajeno = self.alumno(self.curso_ajeno)
        sin_matricula = self.alumno()
        base = Alumno.objects.all()
        self.assertEqual(set(self.alcance.filtrar_alumnos(base, self.periodo, HOY)), {propio})
        self.assertEqual(
            set(self.alcance_todos.filtrar_alumnos(base, self.periodo, HOY)), {propio, ajeno, sin_matricula},
        )

    def test_filtrar_alumnos_no_duplica_con_varias_matriculas(self):
        # Dos matrículas del mismo alumno en el mismo curso (una terminada y otra activa): aparece una sola vez.
        alumno = self.alumno(self.curso_propio, termino=datetime.date(2026, 4, 1))
        self.matricular(alumno, self.curso_propio, desde=datetime.date(2026, 4, 2))
        self.assertEqual(self.alcance.filtrar_alumnos(Alumno.objects.all(), self.periodo, HOY).count(), 1)

    def test_ve_curso_usa_el_periodo_del_propio_curso(self):
        self.assertTrue(self.alcance.ve_curso(self.curso_propio))
        self.assertFalse(self.alcance.ve_curso(self.curso_ajeno))
        self.assertFalse(self.alcance.ve_curso(self.curso_otro_periodo))
        self.asignar(self.profesor, self.curso_otro_periodo)
        self.assertTrue(self.alcance.ve_curso(self.curso_otro_periodo))
        for curso in self.cursos.values():
            self.assertTrue(self.alcance_todos.ve_curso(curso))

    def test_exigir_curso_responde_404_fuera_de_alcance(self):
        self.alcance.exigir_curso(self.curso_propio)
        with self.assertRaises(Http404):
            self.alcance.exigir_curso(self.curso_ajeno)
        self.alcance_todos.exigir_curso(self.curso_ajeno)

    def test_ve_alumno_en_el_curso_propio_ajeno_y_sin_matricula(self):
        propio = self.alumno(self.curso_propio)
        ajeno = self.alumno(self.curso_ajeno)
        sin_matricula = self.alumno()
        self.assertTrue(self.alcance.ve_alumno(propio, self.periodo, HOY))
        self.assertFalse(self.alcance.ve_alumno(ajeno, self.periodo, HOY))
        self.assertFalse(self.alcance.ve_alumno(sin_matricula, self.periodo, HOY))
        for alumno in (propio, ajeno, sin_matricula):
            self.assertTrue(self.alcance_todos.ve_alumno(alumno, self.periodo, HOY))

    def test_ve_alumno_que_dejo_el_curso_igual_que_alertas(self):
        retirado = self.alumno(self.curso_propio, termino=HOY - datetime.timedelta(days=1))
        self.assertTrue(self.alcance.ve_alumno(retirado, self.periodo, HOY))

    def test_no_ve_al_alumno_trasladado_a_un_curso_ajeno(self):
        alumno = self.alumno(self.curso_propio, termino=datetime.date(2026, 5, 1))
        self.matricular(alumno, self.curso_ajeno, desde=datetime.date(2026, 5, 2))
        self.assertFalse(self.alcance.ve_alumno(alumno, self.periodo, HOY))
        otro = AlcanceSesion(self.funcionario(self.rol_seleccionados))
        self.asignar(otro.funcionario, self.curso_ajeno)
        self.assertTrue(otro.ve_alumno(alumno, self.periodo, HOY))

    def test_ve_alumno_sin_periodo_solo_para_quien_ve_todos(self):
        alumno = self.alumno(self.curso_propio)
        self.assertFalse(self.alcance.ve_alumno(alumno, None, HOY))
        self.assertTrue(self.alcance_todos.ve_alumno(alumno, None, HOY))

    def test_exigir_alumno_responde_404_fuera_de_alcance(self):
        propio = self.alumno(self.curso_propio)
        ajeno = self.alumno(self.curso_ajeno)
        self.alcance.exigir_alumno(propio, self.periodo, HOY)
        with self.assertRaises(Http404):
            self.alcance.exigir_alumno(ajeno, self.periodo, HOY)

    def test_sin_acceso_no_ve_ni_abre_nada(self):
        sin_acceso = AlcanceSesion(self.funcionario(self.rol_todos, cuenta_activa=False))
        alumno = self.alumno(self.curso_propio)
        self.assertFalse(sin_acceso.filtrar_cursos(Curso.objects.all(), self.periodo).exists())
        self.assertFalse(sin_acceso.filtrar_alumnos(Alumno.objects.all(), self.periodo, HOY).exists())
        self.assertFalse(sin_acceso.ve_curso(self.curso_propio))
        self.assertFalse(sin_acceso.ve_alumno(alumno, self.periodo, HOY))
