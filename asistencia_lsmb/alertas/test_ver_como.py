"""«Ver como»: identidad simulada, alcance, vistas, solo lectura y banner."""
import datetime
import itertools
import json
from unittest import mock

from django.contrib.auth.models import AnonymousUser
from django.test import Client, RequestFactory, TestCase
from django.utils import timezone

from academico.models import Alumno, Curso, EstadoMatricula, Matricula, PeriodoAcademico
from administracion.services.admin_sistema import asegurar_admin_sistema
from alertas.funcionario_simulado import FuncionarioSimulado, es_simulado
from alertas.models import (
    Alerta, Cargo, Cuenta, Estado, EstadoAlumno, Funcionario, Permiso, Rol, RolPermiso,
)
from alertas.queries.alcance_queries import cursos_en_alcance, tiene_permiso, ve_todos_los_cursos
from alertas.services import ver_como
from alertas.services.alcance_sesion import AlcanceSesion, alcance_de_sesion
from alertas.services.campana_service import datos_campana
from alertas.services.identidad import funcionario_actual, funcionario_real, puede_ver_como, simulacion_de
from inicio.test_utils import autenticar_funcionario, usuario_para_funcionario

TODOS = Rol.ALCANCE_TODOS
SELECCIONADOS = Rol.ALCANCE_SELECCIONADOS
UN_DIA = datetime.timedelta(days=1)


class BaseVerComo(TestCase):
    def setUp(self):
        self.hoy = timezone.localdate()
        self.periodo = PeriodoAcademico.objects.create(
            anio=self.hoy.year, fecha_inicio=self.hoy - 60 * UN_DIA, fecha_fin=self.hoy + 60 * UN_DIA,
        )
        self.periodo_anterior = PeriodoAcademico.objects.create(
            anio=self.hoy.year - 1, fecha_inicio=self.hoy - 425 * UN_DIA, fecha_fin=self.hoy - 365 * UN_DIA,
        )
        self.curso_1a = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="A")
        self.curso_1b = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="B")
        self.curso_2a = Curso.objects.create(periodo=self.periodo, nivel=2, grupo="A")
        self.curso_antiguo = Curso.objects.create(periodo=self.periodo_anterior, nivel=1, grupo="A")
        self.cargo = Cargo.objects.create(nombre="Cargo de los tests de Ver como")
        self.rol_admin = self._rol(
            "Admin de prueba", TODOS, ver_como.PERMISO_VER_COMO, "cargar_datos", "revisar_alertas", "configurar_umbrales",
        )
        self.rol_jefe = self._rol("Profesor jefe de prueba", SELECCIONADOS, "revisar_alertas")
        self.rol_sin_permisos = self._rol("Rol sin permisos de prueba", SELECCIONADOS)
        self.rol_con_todo = self._rol("Rol con todos los cursos de prueba", TODOS, "cargar_datos")
        self._n = itertools.count(1)
        self.admin = self._funcionario(self.rol_admin)
        self.cliente = Client()
        autenticar_funcionario(self.cliente, self.admin)

    def _rol(self, nombre, alcance, *codigos):
        rol = Rol.objects.create(nombre=nombre, alcance=alcance)
        for codigo in codigos:
            permiso, _ = Permiso.objects.get_or_create(codigo=codigo, defaults={"nombre": codigo})
            RolPermiso.objects.create(rol=rol, permiso=permiso)
        return rol

    def _funcionario(self, rol, activo=True, cuenta_activa=True):
        n = next(self._n)
        funcionario = Funcionario.objects.create(
            cargo=self.cargo, rut=f"{n}3000000-{n}", nombre=f"Funcionario {n}", email=f"vc{n}@liceo.cl", activo=activo,
        )
        Cuenta.objects.create(funcionario=funcionario, rol=rol, activo=cuenta_activa)
        return funcionario

    def _solicitud(self, funcionario=None, sesion=None):
        """Solicitud sin cliente HTTP: la sesión es un dict (basta para get/pop/[])."""
        request = RequestFactory().get("/")
        request.user = usuario_para_funcionario(funcionario) if funcionario is not None else AnonymousUser()
        request.session = {} if sesion is None else sesion
        return request

    def _simular(self, rol, *cursos, cliente=None):
        cliente = cliente or self.cliente
        datos = {"rol": rol.pk, "cursos": [curso.pk for curso in cursos]}
        return cliente.post("/ver-como/", datos)

    def _guardado(self, cliente=None):
        return (cliente or self.cliente).session.get(ver_como.CLAVE_SESION)


class IdentidadTests(BaseVerComo):
    def _sesion(self, rol, *cursos):
        return {ver_como.CLAVE_SESION: {"rol_id": rol.pk, "cursos": [curso.pk for curso in cursos]}}

    def test_sin_simulacion_la_identidad_efectiva_es_la_real(self):
        request = self._solicitud(self.admin)
        self.assertIsNone(simulacion_de(request))
        self.assertEqual(funcionario_actual(request), self.admin)
        self.assertEqual(funcionario_real(request), self.admin)

    def test_con_simulacion_la_efectiva_es_simulada_y_la_real_no_cambia(self):
        request = self._solicitud(self.admin, self._sesion(self.rol_jefe, self.curso_1a))
        efectiva = funcionario_actual(request)
        self.assertIsInstance(efectiva, FuncionarioSimulado)
        self.assertEqual(efectiva.rol, self.rol_jefe)
        self.assertEqual(efectiva.curso_ids, frozenset({self.curso_1a.pk}))
        self.assertEqual(efectiva.real, self.admin)
        self.assertEqual(funcionario_real(request), self.admin)

    def test_sin_el_permiso_se_ignora_lo_guardado_en_la_sesion(self):
        profesor = self._funcionario(self.rol_jefe)
        request = self._solicitud(profesor, self._sesion(self.rol_admin))
        self.assertIsNone(simulacion_de(request))
        self.assertEqual(funcionario_actual(request), profesor)
        self.assertFalse(puede_ver_como(request))

    def test_si_la_cuenta_pierde_el_permiso_deja_de_valer(self):
        request = self._solicitud(self.admin, self._sesion(self.rol_jefe))
        self.assertIsNotNone(simulacion_de(request))
        RolPermiso.objects.filter(rol=self.rol_admin, permiso__codigo=ver_como.PERMISO_VER_COMO).delete()
        self.assertIsNone(simulacion_de(request))
        self.assertEqual(funcionario_actual(request), self.admin)

    def test_un_rol_que_ya_no_existe_se_ignora(self):
        sesion = self._sesion(self.rol_jefe)
        self.rol_jefe.delete()
        self.assertIsNone(simulacion_de(self._solicitud(self.admin, sesion)))

    def test_datos_corruptos_en_la_sesion_se_ignoran_sin_error(self):
        malos = [
            "texto", 5, [], None, {}, {"rol_id": "1"}, {"rol_id": True}, {"rol_id": 1.5},
            {"rol_id": self.rol_jefe.pk, "cursos": "1"}, {"rol_id": self.rol_jefe.pk, "cursos": {"a": 1}},
        ]
        for dato in malos:
            with self.subTest(dato=dato):
                request = self._solicitud(self.admin, {ver_como.CLAVE_SESION: dato})
                self.assertIsNone(simulacion_de(request))
                self.assertEqual(funcionario_actual(request), self.admin)

    def test_en_la_lista_de_cursos_solo_cuentan_los_enteros(self):
        sesion = {ver_como.CLAVE_SESION: {"rol_id": self.rol_jefe.pk, "cursos": [self.curso_1a.pk, True, "2", None, 7.5]}}
        simulado = simulacion_de(self._solicitud(self.admin, sesion))
        self.assertEqual(simulado.curso_ids, frozenset({self.curso_1a.pk}))

    def test_si_la_cuenta_real_esta_inactiva_no_hay_identidad(self):
        sesion = self._sesion(self.rol_jefe)
        for nombre, funcionario in {
            "cuenta inactiva": self._funcionario(self.rol_admin, cuenta_activa=False),
            "funcionario inactivo": self._funcionario(self.rol_admin, activo=False),
        }.items():
            with self.subTest(caso=nombre):
                request = self._solicitud(funcionario, dict(sesion))
                self.assertIsNone(funcionario_real(request))
                self.assertIsNone(simulacion_de(request))
                self.assertIsNone(funcionario_actual(request))

    def test_puede_ver_como_se_calcula_una_vez_por_solicitud(self):
        request = self._solicitud(self.admin)
        funcionario_real(request)  # deja en memoria la cuenta y el funcionario de la sesión
        with self.assertNumQueries(1):
            self.assertTrue(puede_ver_como(request))
            self.assertTrue(puede_ver_como(request))
        otra = self._solicitud(self._funcionario(self.rol_jefe))
        self.assertFalse(puede_ver_como(otra))
        self.assertFalse(puede_ver_como(otra))  # un False también se recuerda

    def test_sin_sesion_ni_usuario(self):
        self.assertIsNone(funcionario_actual(self._solicitud()))
        sin_atributo_session = RequestFactory().get("/")
        sin_atributo_session.user = usuario_para_funcionario(self.admin)
        self.assertEqual(funcionario_actual(sin_atributo_session), self.admin)

    def test_activar_y_desactivar_guardan_y_quitan(self):
        request = self._solicitud(self.admin)
        ver_como.activar(request, self.rol_jefe, [self.curso_2a, self.curso_1a, self.curso_1a])
        self.assertEqual(request.session[ver_como.CLAVE_SESION], {
            "rol_id": self.rol_jefe.pk, "cursos": sorted([self.curso_1a.pk, self.curso_2a.pk]),
        })
        self.assertIsNotNone(simulacion_de(request))
        ver_como.desactivar(request)
        ver_como.desactivar(request)  # idempotente
        self.assertIsNone(simulacion_de(request))


class AlcanceSimuladoTests(BaseVerComo):
    def _simulado(self, rol, *cursos):
        return FuncionarioSimulado(rol=rol, curso_ids=[curso.pk for curso in cursos], real=self.admin)

    def test_es_simulado_solo_para_la_identidad_simulada(self):
        self.assertTrue(es_simulado(self._simulado(self.rol_jefe)))
        self.assertFalse(es_simulado(self.admin))
        self.assertFalse(es_simulado(None))
        self.assertFalse(es_simulado(mock.Mock()))  # un Mock tiene cualquier atributo, pero no es True

    def test_la_identidad_simulada_no_toca_la_base_de_datos(self):
        simulado = self._simulado(self.rol_jefe)
        self.assertIsNone(simulado.pk)
        self.assertIsNotNone(simulado.alertas_vistas_hasta.tzinfo)
        self.assertEqual(Funcionario.objects.filter(pk=simulado.pk).count(), 0)

    def test_los_permisos_son_los_del_rol_simulado_no_los_del_real(self):
        self.assertTrue(tiene_permiso(self.admin, "cargar_datos"))
        sin = self._simulado(self.rol_sin_permisos)
        self.assertFalse(tiene_permiso(sin, "cargar_datos"))
        jefe = self._simulado(self.rol_jefe)
        self.assertTrue(tiene_permiso(jefe, "revisar_alertas"))
        self.assertFalse(tiene_permiso(jefe, "cargar_datos"))
        self.assertFalse(tiene_permiso(jefe, "codigo_inexistente"))

    def test_rol_de_todos_los_cursos(self):
        simulado = self._simulado(self.rol_con_todo, self.curso_1a)  # los cursos elegidos no importan
        self.assertTrue(ve_todos_los_cursos(simulado))
        self.assertEqual(
            set(cursos_en_alcance(simulado, self.periodo)), {self.curso_1a, self.curso_1b, self.curso_2a},
        )
        self.assertEqual(set(cursos_en_alcance(simulado, self.periodo_anterior)), {self.curso_antiguo})

    def test_rol_de_cursos_seleccionados_ve_solo_los_elegidos(self):
        simulado = self._simulado(self.rol_jefe, self.curso_1a, self.curso_2a)
        self.assertFalse(ve_todos_los_cursos(simulado))
        self.assertEqual(set(cursos_en_alcance(simulado, self.periodo)), {self.curso_1a, self.curso_2a})

    def test_sin_cursos_elegidos_no_ve_nada(self):
        self.assertFalse(cursos_en_alcance(self._simulado(self.rol_jefe), self.periodo).exists())

    def test_el_periodo_filtra_y_los_ids_ajenos_se_ignoran(self):
        simulado = FuncionarioSimulado(
            rol=self.rol_jefe, curso_ids=[self.curso_1a.pk, self.curso_antiguo.pk, 99999], real=self.admin,
        )
        self.assertEqual(set(cursos_en_alcance(simulado, self.periodo)), {self.curso_1a})
        self.assertEqual(set(cursos_en_alcance(simulado, self.periodo_anterior)), {self.curso_antiguo})

    def test_los_alumnos_visibles_salen_del_alcance_simulado(self):
        vigente = EstadoMatricula.objects.get_or_create(nombre="vigente")[0]
        alumnos = {}
        for clave, curso in (("1a", self.curso_1a), ("1b", self.curso_1b)):
            alumno = Alumno.objects.create(rut=f"{len(alumnos) + 1}4000000-1", nombre=f"Alumno {clave}")
            Matricula.objects.create(
                alumno=alumno, curso=curso, periodo=self.periodo, estado_matricula=vigente,
                fecha_matricula=self.hoy - 30 * UN_DIA,
            )
            alumnos[clave] = alumno
        jefe = AlcanceSesion(self._simulado(self.rol_jefe, self.curso_1a))
        self.assertEqual(set(jefe.alumnos(self.periodo)), {alumnos["1a"]})
        todos = AlcanceSesion(self._simulado(self.rol_con_todo))
        self.assertEqual(set(todos.alumnos(self.periodo)), set(Alumno.objects.all()))
        self.assertTrue(jefe.puede("revisar_alertas"))
        self.assertFalse(jefe.puede("cargar_datos"))

    def test_alcance_de_sesion_usa_la_identidad_simulada(self):
        request = self._solicitud(self.admin, {ver_como.CLAVE_SESION: {"rol_id": self.rol_jefe.pk, "cursos": [self.curso_2a.pk]}})
        alcance = alcance_de_sesion(request)
        self.assertEqual(set(alcance.cursos(self.periodo)), {self.curso_2a})
        self.assertFalse(alcance.ve_todos())
        self.assertFalse(alcance.puede("cargar_datos"))
        sin_simular = alcance_de_sesion(self._solicitud(self.admin))
        self.assertTrue(sin_simular.ve_todos())
        self.assertTrue(sin_simular.puede("cargar_datos"))


class PaginaVerComoTests(BaseVerComo):
    def test_pagina_con_permiso(self):
        respuesta = self.cliente.get("/ver-como/")
        self.assertEqual(respuesta.status_code, 200)
        for rol in (self.rol_jefe, self.rol_admin, self.rol_sin_permisos):
            self.assertContains(respuesta, rol.nombre)
        for curso in (self.curso_1a, self.curso_1b, self.curso_2a):
            self.assertContains(respuesta, f'name="cursos" value="{curso.pk}"')
        self.assertNotContains(respuesta, f'name="cursos" value="{self.curso_antiguo.pk}"')  # solo el período actual

    def test_sin_permiso_no_se_puede_ni_ver_ni_activar(self):
        profesor = self._funcionario(self.rol_jefe)
        cliente = Client()
        autenticar_funcionario(cliente, profesor)
        self.assertEqual(cliente.get("/ver-como/").status_code, 403)
        self.assertEqual(self._simular(self.rol_admin, cliente=cliente).status_code, 403)
        self.assertIsNone(self._guardado(cliente))

    def test_sin_sesion_redirige_al_login(self):
        respuesta = Client().get("/ver-como/")
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(Client().post("/ver-como/", {"rol": self.rol_jefe.pk}).status_code, 302)

    def test_activar_un_rol_de_cursos_seleccionados_guarda_solo_cursos_validos(self):
        respuesta = self.cliente.post("/ver-como/", {
            "rol": self.rol_jefe.pk,
            "cursos": [self.curso_1a.pk, self.curso_antiguo.pk, "99999", "abc", self.curso_2a.pk],
        })
        self.assertRedirects(respuesta, "/monitoreo/", fetch_redirect_response=False)
        self.assertEqual(self._guardado(), {
            "rol_id": self.rol_jefe.pk, "cursos": sorted([self.curso_1a.pk, self.curso_2a.pk]),
        })

    def test_un_rol_de_todos_los_cursos_descarta_los_cursos_marcados(self):
        self._simular(self.rol_con_todo, self.curso_1a)
        self.assertEqual(self._guardado(), {"rol_id": self.rol_con_todo.pk, "cursos": []})

    def test_un_rol_sin_cursos_marcados_es_valido(self):
        self._simular(self.rol_jefe)
        self.assertEqual(self._guardado(), {"rol_id": self.rol_jefe.pk, "cursos": []})

    def test_rol_invalido_no_activa_nada_y_conserva_lo_anterior(self):
        for valor in ("", "abc", "99999", "-1"):
            with self.subTest(rol=valor):
                respuesta = self.cliente.post("/ver-como/", {"rol": valor})
                self.assertEqual(respuesta.status_code, 400)
                self.assertContains(respuesta, "Elige un rol.", status_code=400)
                self.assertIsNone(self._guardado())
        self._simular(self.rol_jefe, self.curso_1a)
        self.cliente.post("/ver-como/", {"rol": "abc"})
        self.assertEqual(self._guardado()["rol_id"], self.rol_jefe.pk)

    def test_se_puede_cambiar_de_rol_mientras_se_simula(self):
        self._simular(self.rol_jefe, self.curso_1a)
        self.assertEqual(self._simular(self.rol_con_todo).status_code, 302)
        self.assertEqual(self._guardado()["rol_id"], self.rol_con_todo.pk)

    def test_la_pagina_muestra_la_seleccion_actual(self):
        self._simular(self.rol_jefe, self.curso_1b)
        html = self.cliente.get("/ver-como/").content.decode()
        self.assertRegex(html, rf'<option value="{self.rol_jefe.pk}"[^>]*selected')
        self.assertRegex(html, rf'value="{self.curso_1b.pk}"\s+class="[^"]*"\s+checked')
        self.assertNotRegex(html, rf'value="{self.curso_1a.pk}"\s+class="[^"]*"\s+checked')

    def test_sin_periodo_la_pagina_funciona(self):
        PeriodoAcademico.objects.all().delete()
        respuesta = self.cliente.get("/ver-como/")
        self.assertContains(respuesta, "No hay un período académico")
        self._simular(self.rol_jefe)
        self.assertEqual(self._guardado()["cursos"], [])


class SalirTests(BaseVerComo):
    def test_salir_quita_la_simulacion_y_vuelve_a_la_pagina_de_origen(self):
        self._simular(self.rol_jefe, self.curso_1a)
        respuesta = self.cliente.post("/ver-como/salir/", {"next": "/alertas/?curso=1"})
        self.assertRedirects(respuesta, "/alertas/?curso=1", fetch_redirect_response=False)
        self.assertIsNone(self._guardado())

    def test_destinos_inseguros_o_vacios_van_a_monitoreo(self):
        for destino in ("", "https://sitio-externo.example/robo", "//sitio-externo.example", "javascript:alert(1)"):
            with self.subTest(next=destino):
                self._simular(self.rol_jefe)
                respuesta = self.cliente.post("/ver-como/salir/", {"next": destino})
                self.assertRedirects(respuesta, "/monitoreo/", fetch_redirect_response=False)
                self.assertIsNone(self._guardado())

    def test_solo_por_post(self):
        self._simular(self.rol_jefe)
        self.assertEqual(self.cliente.get("/ver-como/salir/").status_code, 405)
        self.assertIsNotNone(self._guardado())

    def test_salir_sin_haber_simulado_no_falla(self):
        self.assertEqual(self.cliente.post("/ver-como/salir/").status_code, 302)

    def test_salir_no_exige_el_permiso(self):
        # Quedó la marca en la sesión de alguien que ya no tiene el permiso: igual puede limpiarla.
        profesor = self._funcionario(self.rol_jefe)
        cliente = Client()
        autenticar_funcionario(cliente, profesor)
        sesion = cliente.session
        sesion[ver_como.CLAVE_SESION] = {"rol_id": self.rol_admin.pk, "cursos": []}
        sesion.save()
        self.assertEqual(cliente.post("/ver-como/salir/").status_code, 302)
        self.assertIsNone(self._guardado(cliente))


class SimulacionEnLosModulosTests(BaseVerComo):
    """Lo que se ve mientras se simula es lo del rol simulado, no lo de la cuenta real."""

    def test_administracion_sigue_al_rol_simulado(self):
        self.assertEqual(self.cliente.get("/administracion/").status_code, 200)
        self._simular(self.rol_sin_permisos)
        self.assertEqual(self.cliente.get("/administracion/").status_code, 403)
        self._simular(self.rol_con_todo)
        self.assertEqual(self.cliente.get("/administracion/").status_code, 200)
        self.cliente.post("/ver-como/salir/")
        self.assertEqual(self.cliente.get("/administracion/").status_code, 200)

    def test_configuracion_de_alertas_sigue_al_rol_simulado(self):
        self.assertEqual(self.cliente.get("/alertas/configuracion").status_code, 200)
        self._simular(self.rol_jefe, self.curso_1a)  # el rol jefe no tiene configurar_umbrales
        self.assertEqual(self.cliente.get("/alertas/configuracion").status_code, 403)

    def test_las_paginas_de_lectura_siguen_funcionando(self):
        self._simular(self.rol_jefe, self.curso_1a)
        for url in ("/monitoreo/", "/alertas/", "/asistencia/", "/asistencia/registrar/", "/alumnos/", "/cursos/", "/reportes/"):
            with self.subTest(url=url):
                self.assertEqual(self.cliente.get(url).status_code, 200)

    def test_la_ficha_de_alertas_ofrece_revisar_solo_si_el_rol_simulado_puede(self):
        alerta = self._alerta(self.curso_1a)
        self._simular(self.rol_con_todo)  # sin revisar_alertas
        self.assertFalse(self._puede_revisar(alerta))
        self._simular(self.rol_jefe, self.curso_1a)  # con revisar_alertas y su curso
        self.assertTrue(self._puede_revisar(alerta))
        self._simular(self.rol_jefe, self.curso_1b)  # con permiso pero otro curso
        self.assertFalse(self._puede_revisar(alerta))

    def _puede_revisar(self, alerta):
        from alertas.services.alertas_service import puede_revisar

        request = self._solicitud(self.admin, dict(self.cliente.session))
        return puede_revisar(alerta, funcionario_actual(request))

    _estado = None

    def _alerta(self, curso, nombre="Alumno de prueba"):
        if SimulacionEnLosModulosTests._estado is None or not Estado.objects.filter(pk=self._estado.pk).exists():
            SimulacionEnLosModulosTests._estado = Estado.objects.create(
                nombre="Grave de prueba", umbral_minimo=0, es_no_ideal=True, color="rojo",
            )
        estado = SimulacionEnLosModulosTests._estado
        n = next(self._n)
        alumno = Alumno.objects.create(nombre=nombre, rut=f"{n}5000000-1")
        Matricula.objects.create(
            alumno=alumno, curso=curso, periodo=curso.periodo,
            estado_matricula=EstadoMatricula.objects.get_or_create(nombre="vigente")[0],
            fecha_matricula=self.hoy - 30 * UN_DIA,
        )
        EstadoAlumno.objects.create(alumno=alumno, periodo=curso.periodo, estado=estado, porcentaje_asistencia=60)
        return Alerta.objects.create(alumno=alumno, periodo=curso.periodo, estado=estado)

    def test_la_campana_muestra_solo_las_alertas_de_los_cursos_simulados(self):
        alerta_1a = self._alerta(self.curso_1a, "Alumno de 1A")
        alerta_1b = self._alerta(self.curso_1b, "Alumno de 1B")
        request = self._solicitud(self.admin)
        ids = lambda datos: {alerta["id"] for alerta in datos["alertas"]}  # noqa: E731
        self.assertEqual(ids(datos_campana(funcionario_actual(request))), {alerta_1a.pk, alerta_1b.pk})

        request = self._solicitud(self.admin, {ver_como.CLAVE_SESION: {"rol_id": self.rol_jefe.pk, "cursos": [self.curso_1a.pk]}})
        datos = datos_campana(funcionario_actual(request))
        self.assertEqual(ids(datos), {alerta_1a.pk})
        self.assertEqual(datos["pendientes"], 1)  # para quien simula, todo lo vigente es nuevo

        sin_cursos = self._solicitud(self.admin, {ver_como.CLAVE_SESION: {"rol_id": self.rol_jefe.pk, "cursos": []}})
        self.assertEqual(datos_campana(funcionario_actual(sin_cursos))["alertas"], [])

    def test_el_listado_de_alertas_muestra_solo_los_cursos_simulados(self):
        self._alerta(self.curso_1a, "Alumno visible de 1A")
        self._alerta(self.curso_1b, "Alumno oculto de 1B")
        self._simular(self.rol_jefe, self.curso_1a)
        html = self.cliente.get("/alertas/").content.decode()
        self.assertIn("Alumno visible de 1A", html)
        self.assertNotIn("Alumno oculto de 1B", html)
        self.cliente.post("/ver-como/salir/")
        html = self.cliente.get("/alertas/").content.decode()
        self.assertIn("Alumno visible de 1A", html)
        self.assertIn("Alumno oculto de 1B", html)


class SoloLecturaTests(BaseVerComo):
    def test_sin_simulacion_las_escrituras_funcionan(self):
        respuesta = self.cliente.post("/alertas/campana/vistas/", data="{}", content_type="application/json")
        self.assertEqual(respuesta.status_code, 200)

    def test_mientras_se_simula_se_rechazan_los_metodos_que_escriben(self):
        self._simular(self.rol_jefe, self.curso_1a)
        for metodo in ("post", "put", "patch", "delete"):
            with self.subTest(metodo=metodo):
                respuesta = getattr(self.cliente, metodo)("/asistencia/registrar/")
                self.assertEqual(respuesta.status_code, 403)
                self.assertIn("solo lectura", respuesta.content.decode())
                self.assertTrue(respuesta["Content-Type"].startswith("text/plain"))

    def test_los_metodos_de_lectura_pasan(self):
        self._simular(self.rol_jefe, self.curso_1a)
        self.assertEqual(self.cliente.get("/monitoreo/").status_code, 200)
        self.assertEqual(self.cliente.head("/monitoreo/").status_code, 200)
        self.assertNotEqual(self.cliente.options("/monitoreo/").status_code, 403)

    def test_si_la_solicitud_es_json_el_rechazo_tambien(self):
        self._simular(self.rol_jefe, self.curso_1a)
        casos = {
            "contenido json": dict(data="{}", content_type="application/json"),
            "ajax": dict(headers={"X-Requested-With": "XMLHttpRequest"}),
            "accept json": dict(headers={"Accept": "application/json"}),
        }
        for nombre, opciones in casos.items():
            with self.subTest(caso=nombre):
                respuesta = self.cliente.post("/alertas/campana/vistas/", **opciones)
                self.assertEqual(respuesta.status_code, 403)
                self.assertEqual(json.loads(respuesta.content), {"ok": False, "error": "modo_solo_lectura"})

    def test_la_marca_de_vistas_de_nadie_cambia(self):
        marcas = dict(Funcionario.objects.values_list("pk", "alertas_vistas_hasta"))
        self._simular(self.rol_jefe, self.curso_1a)
        self.cliente.post("/alertas/campana/vistas/", data="{}", content_type="application/json")
        self.assertEqual(dict(Funcionario.objects.values_list("pk", "alertas_vistas_hasta")), marcas)

    def test_cambiar_de_rol_salir_y_cerrar_sesion_siguen_permitidos(self):
        self._simular(self.rol_jefe, self.curso_1a)
        self.assertEqual(self._simular(self.rol_con_todo).status_code, 302)
        self.assertEqual(self.cliente.post("/ver-como/salir/").status_code, 302)
        self._simular(self.rol_jefe)
        respuesta = self.cliente.post("/logout/")
        self.assertEqual(respuesta.status_code, 302)
        self.assertNotIn("_auth_user_id", self.cliente.session)

    def test_si_la_cuenta_ya_no_tiene_el_permiso_no_se_bloquea_nada(self):
        self._simular(self.rol_jefe, self.curso_1a)
        RolPermiso.objects.filter(rol=self.rol_admin, permiso__codigo=ver_como.PERMISO_VER_COMO).delete()
        respuesta = self.cliente.post("/alertas/campana/vistas/", data="{}", content_type="application/json")
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotContains(self.cliente.get("/monitoreo/"), "solo lectura")

    def test_un_usuario_normal_nunca_es_bloqueado(self):
        profesor = self._funcionario(self.rol_jefe)
        cliente = Client()
        autenticar_funcionario(cliente, profesor)
        sesion = cliente.session
        sesion[ver_como.CLAVE_SESION] = {"rol_id": self.rol_admin.pk, "cursos": []}
        sesion.save()
        respuesta = cliente.post("/alertas/campana/vistas/", data="{}", content_type="application/json")
        self.assertEqual(respuesta.status_code, 200)


class InterfazTests(BaseVerComo):
    def test_el_aviso_aparece_solo_mientras_se_simula(self):
        self.assertNotContains(self.cliente.get("/monitoreo/"), "Estás viendo el sistema como")
        self._simular(self.rol_jefe, self.curso_1a, self.curso_2a)
        respuesta = self.cliente.get("/monitoreo/")
        self.assertContains(respuesta, "Estás viendo el sistema como")
        self.assertContains(respuesta, self.rol_jefe.nombre)
        self.assertContains(respuesta, "solo lectura")
        self.assertContains(respuesta, str(self.curso_1a))
        self.assertContains(respuesta, str(self.curso_2a))
        self.assertNotContains(respuesta, str(self.curso_1b))
        self.assertContains(respuesta, 'action="/ver-como/salir/"')
        self.assertContains(respuesta, 'name="next" value="/monitoreo/"')
        self.cliente.post("/ver-como/salir/")
        self.assertNotContains(self.cliente.get("/monitoreo/"), "Estás viendo el sistema como")

    def test_un_rol_de_todos_los_cursos_no_lista_cursos_en_el_aviso(self):
        self._simular(self.rol_con_todo, self.curso_1a)
        respuesta = self.cliente.get("/monitoreo/")
        self.assertContains(respuesta, self.rol_con_todo.nombre)
        self.assertNotContains(respuesta, "cursos:")

    def test_el_aviso_se_ve_tambien_cuando_la_pagina_responde_403_al_rol_simulado(self):
        self._simular(self.rol_sin_permisos)
        self.assertEqual(self.cliente.get("/administracion/").status_code, 403)
        self.assertContains(self.cliente.get("/monitoreo/"), "Estás viendo el sistema como")

    def test_el_acceso_del_menu_solo_lo_ve_quien_tiene_el_permiso(self):
        self.assertContains(self.cliente.get("/monitoreo/"), 'href="/ver-como/"')
        profesor = self._funcionario(self.rol_con_todo)
        cliente = Client()
        autenticar_funcionario(cliente, profesor)
        self.assertNotContains(cliente.get("/monitoreo/"), 'href="/ver-como/"')

    def test_el_acceso_del_menu_sigue_visible_mientras_se_simula(self):
        self._simular(self.rol_sin_permisos)  # el rol simulado no tiene el permiso, pero la cuenta real sí
        self.assertContains(self.cliente.get("/monitoreo/"), 'href="/ver-como/"')


class PermisoTests(TestCase):
    def test_el_permiso_existe_tras_las_migraciones(self):
        self.assertTrue(Permiso.objects.filter(codigo=ver_como.PERMISO_VER_COMO).exists())

    def test_la_cuenta_de_administracion_lo_recibe(self):
        asegurar_admin_sistema("administracion@lsmb.cl")
        funcionario = Funcionario.objects.get(email="administracion@lsmb.cl")
        self.assertTrue(tiene_permiso(funcionario, ver_como.PERMISO_VER_COMO))

    def test_ningun_otro_rol_lo_recibe_solo(self):
        self.assertFalse(RolPermiso.objects.filter(permiso__codigo=ver_como.PERMISO_VER_COMO).exists())
