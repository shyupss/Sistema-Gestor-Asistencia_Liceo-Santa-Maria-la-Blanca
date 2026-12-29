"""Página /alertas/: el listado con datos reales (filtros, paginación y tarjetas)."""
import datetime
import itertools

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from academico.models import Alumno, Curso, EstadoMatricula, Matricula, PeriodoAcademico
from alertas.models import (
    Alerta, Cargo, Cuenta, Estado, EstadoAlumno, Funcionario, FuncionarioCurso,
    HistorialEstadoAlumno, Rol,
)
from inicio.test_utils import autenticar_funcionario

UN_DIA = datetime.timedelta(days=1)
CORREO_TODOS = "todos@liceo.cl"
CORREO_POCOS = "pocos@liceo.cl"


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class PaginaAlertasBase(TestCase):
    def setUp(self):
        self.ahora = timezone.now()
        self.hoy = timezone.localdate(self.ahora)
        self.periodo = PeriodoAcademico.objects.create(
            anio=self.hoy.year, fecha_inicio=self.hoy - 200 * UN_DIA, fecha_fin=self.hoy + 100 * UN_DIA,
        )
        self.c1a = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="A")
        self.c4b = Curso.objects.create(periodo=self.periodo, nivel=4, grupo="B")
        self.grave = Estado.objects.create(nombre="Grave", umbral_minimo=0, es_no_ideal=True, color="rojo")
        self.leve = Estado.objects.create(nombre="Leve", umbral_minimo=75, es_no_ideal=True, color="amarillo")
        self.bien = Estado.objects.create(nombre="Bien", umbral_minimo=90, es_no_ideal=False, color="verde")
        cargo = Cargo.objects.create(nombre="Cargo de prueba")
        rol_todos = Rol.objects.create(nombre="Rol todos", alcance=Rol.ALCANCE_TODOS)
        rol_pocos = Rol.objects.create(nombre="Rol pocos", alcance=Rol.ALCANCE_SELECCIONADOS)
        todos = Funcionario.objects.create(cargo=cargo, rut="10000000-1", nombre="Todos", email=CORREO_TODOS)
        pocos = Funcionario.objects.create(cargo=cargo, rut="20000000-2", nombre="Pocos", email=CORREO_POCOS)
        Cuenta.objects.create(funcionario=todos, rol=rol_todos)
        Cuenta.objects.create(funcionario=pocos, rol=rol_pocos)
        self.funcionario_todos = todos
        self.funcionario_pocos = pocos
        FuncionarioCurso.objects.create(funcionario=pocos, curso=self.c1a)
        self._ruts = itertools.count(1)
        autenticar_funcionario(self.client, todos)

    def _caso(self, curso, estado, dias=0, porcentaje=50, anterior=None, nombre=None):
        n = next(self._ruts)
        alumno = Alumno.objects.create(nombre=nombre or f"Alumno {n}", rut=f"{n:08d}-1")
        Matricula.objects.create(
            alumno=alumno, curso=curso, periodo=self.periodo,
            estado_matricula=EstadoMatricula.objects.get_or_create(nombre="vigente")[0],
            fecha_matricula=self.hoy - 150 * UN_DIA,
        )
        EstadoAlumno.objects.create(
            alumno=alumno, periodo=self.periodo, estado=estado, porcentaje_asistencia=porcentaje,
        )
        if anterior is not None:
            HistorialEstadoAlumno.objects.create(
                alumno=alumno, periodo=self.periodo, estado_nuevo=estado, estado_anterior=anterior,
            )
        alerta = Alerta.objects.create(alumno=alumno, periodo=self.periodo, estado=estado)
        Alerta.objects.filter(pk=alerta.pk).update(fecha_creacion=self.ahora - dias * UN_DIA)
        return alerta

    def _get(self, **parametros):
        return self.client.get(reverse("alertas"), parametros)

    @staticmethod
    def _ids(respuesta):
        return [t["id"] for t in respuesta.context["page_obj"]]


class ListadoRealTests(PaginaAlertasBase):
    def test_responde_200_y_dibuja_las_tarjetas_con_datos_reales(self):
        self._caso(self.c4b, self.grave, porcentaje=30, anterior=self.leve, nombre="Eduardo Montecinos")
        respuesta = self._get()
        self.assertEqual(respuesta.status_code, 200)
        html = respuesta.content.decode()
        self.assertIn("Eduardo Montecinos", html)
        self.assertIn("IV° Medio B", html)
        self.assertIn("La asistencia es 30%, por debajo del 75%.", html)
        self.assertIn("Leve &rarr; Grave", html)

    def test_sin_nivel_anterior_no_se_dibuja_la_linea_con_la_flecha(self):
        self._caso(self.c1a, self.grave)
        html = self._get().content.decode()
        self.assertNotIn("None", html.split("<article", 1)[1])
        self.assertNotIn("&rarr;", html.split("<article", 1)[1])

    def test_un_nivel_gris_se_dibuja_con_clases_que_existen(self):
        gris = Estado.objects.create(nombre="Neutro", umbral_minimo=50, es_no_ideal=True)  # color por defecto: gris
        self._caso(self.c1a, gris, anterior=self.leve)
        html = self._get().content.decode()
        tarjeta = html.split("<article", 1)[1].split("</article>", 1)[0]
        self.assertIn("border-l-gris-texto", tarjeta)
        self.assertIn("bg-gris-claro", tarjeta)
        for inexistente in ("border-l-gris ", "bg-gris-fondo", "text-gris-oscuro", "text-gris \""):
            self.assertNotIn(inexistente, tarjeta)

    def test_las_alertas_recientes_van_primero(self):
        vieja = self._caso(self.c1a, self.grave, dias=10)
        nueva = self._caso(self.c1a, self.grave, dias=1)
        self.assertEqual(self._ids(self._get()), [nueva.pk, vieja.pk])
        self.assertEqual(self._ids(self._get(orden="antiguos")), [vieja.pk, nueva.pk])

    def test_pagina_de_a_nueve_y_respeta_per_page_y_page(self):
        for _ in range(12):
            self._caso(self.c1a, self.grave)
        self.assertEqual(len(self._ids(self._get())), 9)
        self.assertEqual(len(self._ids(self._get(page=2))), 3)
        self.assertEqual(len(self._ids(self._get(per_page=18))), 12)
        self.assertEqual(self._get(per_page=18).context["per_page"], 18)
        self.assertEqual(len(self._ids(self._get(page=999))), 3)   # fuera de rango: última página
        self.assertEqual(len(self._ids(self._get(page="abc"))), 9)  # inválida: primera página
        self.assertEqual(self._get(per_page="x").context["per_page"], 9)

    def test_no_se_pierden_alertas_entre_paginas(self):
        creadas = {self._caso(self.c1a, self.grave, dias=i % 5).pk for i in range(20)}
        vistas = []
        for pagina in (1, 2, 3):
            vistas += self._ids(self._get(page=pagina))
        self.assertEqual(sorted(vistas), sorted(creadas))
        self.assertEqual(len(vistas), len(set(vistas)))

    def test_el_orden_es_estable_con_la_misma_fecha(self):
        alertas = [self._caso(self.c1a, self.grave, dias=3) for _ in range(5)]
        Alerta.objects.update(fecha_creacion=self.ahora - 3 * UN_DIA)
        ids = self._ids(self._get())
        self.assertEqual(ids, sorted((a.pk for a in alertas), reverse=True))

    def test_sin_alertas_muestra_el_aviso_vacio(self):
        respuesta = self._get()
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("No hay alertas que mostrar", respuesta.content.decode())


class FiltrosTests(PaginaAlertasBase):
    def test_las_pastillas_traen_el_nivel_y_su_cuenta(self):
        for _ in range(3):
            self._caso(self.c1a, self.grave)
        self._caso(self.c4b, self.leve)
        niveles = self._get().context["niveles_filtros"]
        self.assertEqual([(n["nombre"], n["cuenta"], n["activo"]) for n in niveles],
                         [("Grave", 3, False), ("Leve", 1, False)])

    def test_el_filtro_de_nivel_filtra_pero_las_cuentas_no_cambian(self):
        for _ in range(3):
            self._caso(self.c1a, self.grave)
        leve = self._caso(self.c4b, self.leve)
        respuesta = self._get(nivel=self.leve.pk)
        self.assertEqual(self._ids(respuesta), [leve.pk])
        self.assertEqual([n["cuenta"] for n in respuesta.context["niveles_filtros"]], [3, 1])
        self.assertEqual(respuesta.context["niveles_activos"], [self.leve.pk])

    def test_los_niveles_repetidos_suman(self):
        for estado in (self.grave, self.leve):
            self._caso(self.c1a, estado)
        respuesta = self.client.get(reverse("alertas") + f"?nivel={self.leve.pk}&nivel={self.grave.pk}")
        self.assertEqual(len(self._ids(respuesta)), 2)
        self.assertEqual(respuesta.context["niveles_activos"], [self.grave.pk, self.leve.pk])

    def test_un_nivel_invalido_se_ignora_sin_error(self):
        self._caso(self.c1a, self.grave)
        for valor in ("abc", "", "999999", "-1", str(self.bien.pk), "1.5"):
            with self.subTest(valor=valor):
                respuesta = self._get(nivel=valor)
                self.assertEqual(respuesta.status_code, 200)
                self.assertEqual(len(self._ids(respuesta)), 1)
                self.assertEqual(respuesta.context["niveles_activos"], [])

    def test_el_selector_de_curso_viene_de_la_bd_y_filtra_por_id(self):
        en_1a = self._caso(self.c1a, self.grave)
        self._caso(self.c4b, self.grave)
        respuesta = self._get(curso=self.c1a.pk)
        self.assertEqual(self._ids(respuesta), [en_1a.pk])
        self.assertEqual(respuesta.context["curso_actual"], str(self.c1a.pk))
        self.assertEqual(respuesta.context["opciones_curso"], [
            ("todos", "Todos los cursos"), (str(self.c1a.pk), "I° Medio A"), (str(self.c4b.pk), "IV° Medio B"),
        ])

    def test_un_curso_invalido_equivale_a_todos(self):
        self._caso(self.c1a, self.grave)
        self._caso(self.c4b, self.grave)
        for valor in ("4b", "abc", "999999"):
            with self.subTest(valor=valor):
                respuesta = self._get(curso=valor)
                self.assertEqual(len(self._ids(respuesta)), 2)
                self.assertEqual(respuesta.context["curso_actual"], "todos")

    def test_un_funcionario_acotado_solo_ve_y_elige_sus_cursos(self):
        autenticar_funcionario(self.client, self.funcionario_pocos)
        propia = self._caso(self.c1a, self.grave)
        self._caso(self.c4b, self.grave)
        respuesta = self._get(curso=self.c4b.pk)  # existe, pero no es de su alcance
        self.assertEqual(self._ids(respuesta), [propia.pk])
        self.assertEqual(respuesta.context["curso_actual"], "todos")
        self.assertEqual([valor for valor, _ in respuesta.context["opciones_curso"]],
                         ["todos", str(self.c1a.pk)])
        self.assertEqual([n["cuenta"] for n in respuesta.context["niveles_filtros"]], [1, 0])

    def test_el_rango_todas_incluye_las_vigentes_antiguas(self):
        vieja = self._caso(self.c1a, self.grave, dias=400)
        reciente = self._caso(self.c1a, self.grave, dias=2)
        self.assertEqual(self._ids(self._get()), [reciente.pk])
        self.assertEqual(self._ids(self._get(rango="30d")), [reciente.pk])
        respuesta = self._get(rango="todas")
        self.assertEqual(self._ids(respuesta), [reciente.pk, vieja.pk])
        self.assertEqual(respuesta.context["rango_actual"], "todas")
        self.assertIn(("todas", "Todas las vigentes"), respuesta.context["opciones_rango"])

    def test_el_rango_por_defecto_sigue_siendo_30_dias_y_uno_invalido_vuelve_a_el(self):
        respuesta = self._get(rango="quincena")
        self.assertEqual(respuesta.context["rango_actual"], "30d")
        self.assertEqual(respuesta.context["opciones_rango"][0][0], "30d")


class SinDatosTests(PaginaAlertasBase):
    def test_sin_sesion_la_pagina_redirige_al_login(self):
        self._caso(self.c1a, self.grave)
        self.client.logout()
        respuesta = self._get()
        self.assertRedirects(
            respuesta,
            "/?next=/alertas/",
            fetch_redirect_response=False,
        )

    def test_sin_periodo_del_anio_la_pagina_responde_vacia(self):
        self._caso(self.c1a, self.grave)
        PeriodoAcademico.objects.update(anio=self.hoy.year - 5)
        respuesta = self._get()
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(self._ids(respuesta), [])


class ConsultasTests(PaginaAlertasBase):
    def _contar(self, **parametros):
        with CaptureQueriesContext(connection) as contexto:
            self.assertEqual(self._get(**parametros).status_code, 200)
        return len(contexto.captured_queries)

    def test_las_consultas_no_crecen_con_las_alertas(self):
        for i in range(4):
            self._caso((self.c1a, self.c4b)[i % 2], (self.grave, self.leve)[i % 2], anterior=self.bien)
        pocas = self._contar()
        for i in range(40):
            self._caso((self.c1a, self.c4b)[i % 2], (self.grave, self.leve)[i % 2], anterior=self.bien)
        self.assertEqual(self._contar(), pocas)
        self.assertEqual(self._contar(page=2), pocas)
        # Lo importante es que no crezca con las alertas. El tope incluye las consultas de la campana del header
        # (≈8: funcionario, período, alcance, conteo, lista, estados y cursos), la del permiso de «Ver como» del menú
        # y las dos que deciden si se muestran Administración y Configuración de alertas.
        self.assertLessEqual(pocas, 23)
