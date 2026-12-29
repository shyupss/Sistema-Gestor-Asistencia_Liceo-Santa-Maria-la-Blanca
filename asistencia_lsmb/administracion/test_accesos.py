"""Carga inicial de accesos desde la planilla del personal (servicio y comando `crear_accesos`)."""
import datetime
import os
import tempfile
from io import StringIO

import openpyxl
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase

from administracion.permisos import puede_administrar
from academico.models import Curso, PeriodoAcademico
from administracion.services.accesos import AccesosError, clasificar, crear_accesos, leer_planilla, nombre_completo
from alertas.models import Cargo, Cuenta, Estado, EstadoNotificaRol, Funcionario, Permiso, Rol, RolPermiso
from alertas.queries.alcance_queries import cursos_en_alcance
from alertas.queries.destinatario_queries import funcionarios_con_permiso
from inicio.backends import GoogleAccountBackend

ENCABEZADO = ["DOC_RUN", "DOC_DV", "DOC_NOMBRE", "DOC_PATERNO", "DOC_MATERNO", None, "Función ", "correo"]
# RUN con su dígito verificador correcto (módulo 11)
PERSONAS = {
    "rector": (12345678, 5, "JUAN", "DE LA FUENTE", "SOTO", "Docentes", "Director", "director@lsmb.cl"),
    "inspgral": (11111111, 1, "MARÍA", "MUÑOZ", None, "Asistente", "Inspectora general", "inspgral@lsmb.cl"),
    "inspectora": (22222222, 2, "ANA", "PÉREZ", "ROJAS", "Asistente", "inspectora", "inspectora@lsmb.cl"),
    "social": (33333333, 3, "LUZ", "DÍAZ", "VERA", "Asistente", "Asistente Social", "social@lsmb.cl"),
    "docente": (44444444, 4, "PEDRO", "SILVA", "PAZ", "Docentes", "Docente matematica", "docente@lsmb.cl"),
    "auxiliar": (55555555, 5, "LUIS", "TORO", "REY", "Asistente", "Auxiliar", "auxiliar@lsmb.cl"),
    "informatico": (66666666, 6, "CARLA", "RÍOS", "LEÓN", "Asistente", "informatico", "informatico@lsmb.cl"),
}


def _crear_planilla(carpeta, filas, encabezado=ENCABEZADO, nombre="personal.xlsx"):
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.append(encabezado)
    for fila in filas:
        hoja.append(list(fila))
    ruta = os.path.join(carpeta, nombre)
    libro.save(ruta)
    return ruta


class BaseAccesos(TestCase):
    def setUp(self):
        if not Estado.objects.exists():
            call_command("sembrar_estados", stdout=StringIO())
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta = carpeta.name

    def planilla(self, *claves, **kwargs):
        return _crear_planilla(self.carpeta, [PERSONAS[c] for c in claves], **kwargs)

    def cargar(self, ruta, aplicar=True):
        return crear_accesos(leer_planilla(ruta), aplicar=aplicar)


class ClasificarTests(TestCase):
    def test_roles_y_cargos_por_funcion(self):
        casos = {
            "Director": ("Director", "Rector"),
            "Inspectora general": ("Inspector general", "Inspector general"),
            "inspectora": ("Inspector", "Inspector"),
            " Inspector ": ("Inspector", "Inspector"),
            "Asistente Social": ("Trabajadora social", "Trabajadora social"),
            "informatico": ("Informático", "Administrador"),
            "Informático": ("Informático", "Administrador"),
            "Docente de Ingles": ("Profesor", "Profesor"),
            "docente religión": ("Profesor", "Profesor"),
            "Docente": ("Profesor", "Profesor"),
            "Jefa de UTP": ("Jefa de UTP", "Funcionario"),
            "inspectora internado": ("Inspectora internado", "Funcionario"),
            "auxiliar": ("Auxiliar", "Funcionario"),
            None: ("Sin función", "Funcionario"),
            "": ("Sin función", "Funcionario"),
        }
        for funcion, esperado in casos.items():
            with self.subTest(funcion=funcion):
                self.assertEqual(clasificar(funcion), esperado)

    def test_nombre_completo(self):
        self.assertEqual(nombre_completo("JUAN PABLO", "DE LA FUENTE", "SOTO"), "Juan Pablo de la Fuente Soto")
        self.assertEqual(nombre_completo("MARÍA", "MUÑOZ", None), "María Muñoz")


class LeerPlanillaTests(BaseAccesos):
    def test_lee_encabezados_con_espacios_y_la_columna_sin_titulo(self):
        filas = leer_planilla(self.planilla("rector", "inspgral"))
        self.assertEqual([f.numero for f in filas], [2, 3])
        self.assertEqual(filas[0].funcion, "Director")
        self.assertEqual(filas[0].correo, "director@lsmb.cl")
        self.assertEqual(filas[1].materno, None)

    def test_columnas_en_otro_orden(self):
        encabezado = ["correo", "Función", "DOC_MATERNO", "DOC_PATERNO", "DOC_NOMBRE", "DOC_DV", "DOC_RUN"]
        fila = ("a@lsmb.cl", "Director", "SOTO", "PÉREZ", "JUAN", 5, 12345678)
        filas = leer_planilla(_crear_planilla(self.carpeta, [fila], encabezado=encabezado))
        self.assertEqual((filas[0].run, filas[0].dv, filas[0].correo), (12345678, 5, "a@lsmb.cl"))

    def test_omite_filas_vacias(self):
        ruta = _crear_planilla(self.carpeta, [PERSONAS["rector"], [None] * 8, PERSONAS["docente"]])
        self.assertEqual([f.numero for f in leer_planilla(ruta)], [2, 4])

    def test_falta_una_columna(self):
        ruta = _crear_planilla(self.carpeta, [], encabezado=["DOC_RUN", "DOC_DV", "correo"])
        with self.assertRaisesMessage(AccesosError, "Faltan las columnas"):
            leer_planilla(ruta)

    def test_archivo_inexistente(self):
        with self.assertRaisesMessage(AccesosError, "No se pudo abrir"):
            leer_planilla(os.path.join(self.carpeta, "no_existe.xlsx"))


class CrearAccesosTests(BaseAccesos):
    def test_sin_aplicar_no_guarda_nada(self):
        resultado = self.cargar(self.planilla("rector", "docente"), aplicar=False)
        self.assertFalse(resultado.aplicado)
        self.assertEqual((resultado.funcionarios_nuevos, resultado.cuentas_nuevas), (2, 2))
        self.assertEqual(Funcionario.objects.count(), 0)
        self.assertEqual(Cuenta.objects.count(), 0)
        self.assertFalse(Rol.objects.filter(nombre="Rector").exists())
        self.assertFalse(Cargo.objects.filter(nombre="Director").exists())

    def test_aplicar_crea_funcionario_cargo_rol_y_cuenta(self):
        resultado = self.cargar(self.planilla(*PERSONAS))
        self.assertTrue(resultado.aplicado)
        self.assertEqual(resultado.problemas, [])
        self.assertEqual(Funcionario.objects.count(), 7)
        director = Funcionario.objects.get(email="director@lsmb.cl")
        self.assertEqual(
            (director.rut, director.nombre, director.cargo.nombre, director.activo),
            ("12345678-5", "Juan de la Fuente Soto", "Director", True),
        )
        self.assertEqual((director.cuenta.rol.nombre, director.cuenta.activo), ("Rector", True))
        self.assertIsNone(director.cuenta.usuario)  # se crea y se vincula en el primer login
        self.assertIsNone(director.cuenta.google_sub)
        self.assertEqual(Funcionario.objects.get(email="social@lsmb.cl").cuenta.rol.nombre, "Trabajadora social")
        self.assertEqual(Funcionario.objects.get(email="docente@lsmb.cl").cargo.nombre, "Profesor")
        self.assertEqual(Funcionario.objects.get(email="auxiliar@lsmb.cl").cuenta.rol.nombre, "Funcionario")

    def test_los_roles_nuevos_traen_sus_permisos_y_estados(self):
        self.cargar(self.planilla(*PERSONAS))

        def permisos(rol):
            return set(RolPermiso.objects.filter(rol__nombre=rol).values_list("permiso__codigo", flat=True))

        self.assertEqual(permisos("Rector"), {"revisar_alertas", "configurar_umbrales"})
        self.assertEqual(permisos("Inspector general"), {"revisar_alertas", "cargar_datos"})
        self.assertEqual(permisos("Inspector"), {"revisar_alertas"})
        self.assertEqual(permisos("Trabajadora social"), {"revisar_alertas"})
        self.assertEqual(permisos("Administrador"), {"configurar_umbrales", "cargar_datos"})
        self.assertEqual(permisos("Profesor"), {"revisar_alertas"})
        self.assertEqual(permisos("Funcionario"), set())
        self.assertTrue(Rol.objects.get(nombre="Trabajadora social").recibe_todos_los_cursos_marcados)
        self.assertEqual(Rol.objects.get(nombre="Inspector").alcance, Rol.ALCANCE_TODOS)
        self.assertEqual(Rol.objects.get(nombre="Profesor").alcance, Rol.ALCANCE_SELECCIONADOS)
        self.assertEqual(Rol.objects.get(nombre="Funcionario").alcance, Rol.ALCANCE_SELECCIONADOS)
        self.assertEqual(Rol.objects.get(nombre="Rector").alcance, Rol.ALCANCE_TODOS)
        # El Rector se notifica del estado más grave; el Inspector, de todos los no ideales.
        no_ideales = Estado.objects.filter(es_no_ideal=True).order_by("umbral_minimo")
        self.assertEqual(
            list(EstadoNotificaRol.objects.filter(rol__nombre="Rector").values_list("estado_id", flat=True)),
            [no_ideales[0].pk],
        )
        self.assertEqual(EstadoNotificaRol.objects.filter(rol__nombre="Inspector").count(), no_ideales.count())
        self.assertEqual(EstadoNotificaRol.objects.filter(rol__nombre="Profesor").count(), no_ideales.count())

    def test_solo_cargar_datos_abre_administracion(self):
        self.cargar(self.planilla(*PERSONAS))
        quienes = {
            "inspgral@lsmb.cl": True, "informatico@lsmb.cl": True,
            "director@lsmb.cl": False, "inspectora@lsmb.cl": False, "social@lsmb.cl": False,
            "docente@lsmb.cl": False, "auxiliar@lsmb.cl": False,
        }
        for correo, puede in quienes.items():
            with self.subTest(correo=correo):
                self.assertIs(puede_administrar(Funcionario.objects.get(email=correo)), puede)

    def test_idempotente(self):
        ruta = self.planilla(*PERSONAS)
        self.cargar(ruta)
        cuentas = list(Cuenta.objects.values_list("pk", "rol_id"))
        resultado = self.cargar(ruta)
        self.assertTrue(resultado.aplicado)
        self.assertEqual((resultado.funcionarios_nuevos, resultado.cuentas_nuevas, resultado.ya_existian), (0, 0, 7))
        self.assertEqual(resultado.roles_nuevos, [])
        self.assertEqual(list(Cuenta.objects.values_list("pk", "rol_id")), cuentas)

    def test_un_rol_que_ya_existe_no_se_modifica(self):
        rol = Rol.objects.create(nombre="inspector", alcance=Rol.ALCANCE_TODOS)  # otra mayúscula, otros datos
        resultado = self.cargar(self.planilla("inspectora"))
        self.assertNotIn("Inspector", resultado.roles_nuevos)
        cuenta = Cuenta.objects.get(funcionario__email="inspectora@lsmb.cl")
        self.assertEqual(cuenta.rol, rol)
        self.assertEqual((rol.alcance, rol.permisos_asignados.count()), (Rol.ALCANCE_TODOS, 0))

    def test_funcionario_existente_sin_cuenta_recibe_cuenta(self):
        cargo = Cargo.objects.create(nombre="Otro cargo")
        funcionario = Funcionario.objects.create(cargo=cargo, rut="12345678-5", nombre="Nombre previo", email="Director@LSMB.cl")
        resultado = self.cargar(self.planilla("rector"))
        self.assertEqual((resultado.funcionarios_nuevos, resultado.cuentas_nuevas), (0, 1))
        funcionario.refresh_from_db()
        self.assertEqual((funcionario.nombre, funcionario.cargo), ("Nombre previo", cargo))  # sin cambios
        self.assertEqual(funcionario.cuenta.rol.nombre, "Rector")

    def test_cuenta_existente_no_cambia(self):
        self.cargar(self.planilla("docente"))
        cuenta = Cuenta.objects.get()
        rol_nuevo = Rol.objects.create(nombre="Otro rol")
        cuenta.rol, cuenta.activo = rol_nuevo, False
        cuenta.save()
        self.cargar(self.planilla("docente"))
        cuenta.refresh_from_db()
        self.assertEqual((cuenta.rol, cuenta.activo), (rol_nuevo, False))

    def test_sin_estados_avisa(self):
        Estado.objects.all().delete()
        resultado = self.cargar(self.planilla("rector"))
        self.assertTrue(any("sembrar_estados" in aviso for aviso in resultado.avisos))
        self.assertEqual(EstadoNotificaRol.objects.count(), 0)

    def test_faltan_permisos_sin_migrar(self):
        Permiso.objects.filter(codigo="cargar_datos").delete()
        with self.assertRaisesMessage(AccesosError, "cargar_datos"):
            self.cargar(self.planilla("rector"))


class CargosDeLaCargaTests(BaseAccesos):
    """Cada cargo nuevo guarda su rol por defecto y si puede ser profesor jefe; un cargo que ya existe no se toca."""

    def test_el_cargo_nuevo_guarda_su_rol_por_defecto(self):
        self.cargar(self.planilla(*PERSONAS))
        obtenido = {c.nombre: c.rol_por_defecto.nombre for c in Cargo.objects.select_related("rol_por_defecto")}
        self.assertEqual(obtenido, {
            "Director": "Rector", "Inspector general": "Inspector general", "Inspector": "Inspector",
            "Trabajadora social": "Trabajadora social", "Profesor": "Profesor", "Auxiliar": "Funcionario",
            "Informático": "Administrador",
        })

    def test_solo_el_cargo_profesor_puede_ser_profesor_jefe(self):
        self.cargar(self.planilla(*PERSONAS))
        marcados = Cargo.objects.filter(puede_ser_profesor_jefe=True).values_list("nombre", flat=True)
        self.assertEqual(set(marcados), {"Profesor"})

    def test_la_cuenta_toma_el_rol_por_defecto_del_cargo(self):
        rol = Rol.objects.create(nombre="Inspector de turno", alcance=Rol.ALCANCE_TODOS)
        Cargo.objects.create(nombre="Inspector", rol_por_defecto=rol)
        resultado = self.cargar(self.planilla("inspectora"))
        self.assertEqual(Cuenta.objects.get().rol, rol)
        self.assertFalse(Rol.objects.filter(nombre="Inspector").exists())  # no crea el rol que sale de la función
        self.assertEqual(resultado.roles_nuevos, [])
        self.assertEqual(dict(resultado.cuentas_por_rol), {"Inspector de turno": 1})

    def test_un_cargo_sin_rol_por_defecto_usa_el_rol_de_la_funcion_y_no_se_modifica(self):
        cargo = Cargo.objects.create(nombre="Profesor")
        self.cargar(self.planilla("docente"))
        self.assertEqual(Cuenta.objects.get().rol.nombre, "Profesor")
        cargo.refresh_from_db()
        self.assertIsNone(cargo.rol_por_defecto)
        self.assertFalse(cargo.puede_ser_profesor_jefe)

    def test_un_cargo_existente_con_otra_configuracion_no_se_toca(self):
        rol = Rol.objects.create(nombre="Rol elegido por el liceo")
        cargo = Cargo.objects.create(nombre="profesor", rol_por_defecto=rol, puede_ser_profesor_jefe=False)
        self.cargar(self.planilla("docente"))
        cargo.refresh_from_db()
        self.assertEqual((cargo.rol_por_defecto, cargo.puede_ser_profesor_jefe), (rol, False))
        self.assertEqual(Cuenta.objects.get().rol, rol)

    def test_un_funcionario_existente_sin_cuenta_recibe_el_rol_por_defecto_de_su_cargo(self):
        rol = Rol.objects.create(nombre="Rol del cargo")
        cargo = Cargo.objects.create(nombre="Otro cargo", rol_por_defecto=rol)
        Funcionario.objects.create(cargo=cargo, rut="12345678-5", nombre="Nombre previo", email="director@lsmb.cl")
        self.cargar(self.planilla("rector"))
        self.assertEqual(Cuenta.objects.get().rol, rol)

    def test_sin_aplicar_no_deja_cargos_ni_roles(self):
        self.cargar(self.planilla("docente"), aplicar=False)
        self.assertEqual((Cargo.objects.count(), Rol.objects.count()), (0, 0))


class AlcanceDeLosRolesBaseTests(BaseAccesos):
    """Lo que espera el liceo: los inspectores ven todos los cursos; el profesor jefe, solo el suyo."""

    def setUp(self):
        super().setUp()
        self.periodo = PeriodoAcademico.objects.create(
            anio=2026, fecha_inicio=datetime.date(2026, 3, 1), fecha_fin=datetime.date(2026, 12, 31),
        )
        self.curso_a = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="A")
        self.curso_b = Curso.objects.create(periodo=self.periodo, nivel=2, grupo="B")
        self.cargar(self.planilla("inspectora", "inspgral", "docente"))
        self.inspectora = Funcionario.objects.get(email="inspectora@lsmb.cl")
        self.docente = Funcionario.objects.get(email="docente@lsmb.cl")

    def _jefe(self, curso, funcionario):
        curso.profesor_jefe = funcionario
        curso.save()

    def test_el_inspector_ve_todos_los_cursos(self):
        self.assertCountEqual(cursos_en_alcance(self.inspectora, self.periodo), [self.curso_a, self.curso_b])

    def test_el_profesor_sin_jefatura_no_ve_ningun_curso(self):
        self.assertEqual(list(cursos_en_alcance(self.docente, self.periodo)), [])

    def test_el_profesor_jefe_ve_solo_su_curso(self):
        self._jefe(self.curso_a, self.docente)
        self.assertEqual(list(cursos_en_alcance(self.docente, self.periodo)), [self.curso_a])

    def test_cambiar_la_jefatura_cambia_quien_ve_el_curso_sin_tocar_el_rol(self):
        self._jefe(self.curso_a, self.docente)
        self._jefe(self.curso_a, None)
        self.assertEqual(list(cursos_en_alcance(self.docente, self.periodo)), [])

    def test_el_profesor_es_destinatario_de_alertas_y_el_inspector_tambien(self):
        destinatarios = set(funcionarios_con_permiso("revisar_alertas"))
        self.assertTrue({self.docente, self.inspectora} <= destinatarios)


class ProblemasTests(BaseAccesos):
    def _con_problema(self, fila):
        return _crear_planilla(self.carpeta, [PERSONAS["rector"], fila, PERSONAS["docente"]])

    def test_dv_incorrecto(self):
        resultado = self.cargar(self._con_problema((22222222, 9, "A", "B", None, "x", "Director", "x@lsmb.cl")))
        self.assertEqual(resultado.problemas, [(3, "el dígito verificador no corresponde al RUN")])

    def test_correo_invalido_y_run_vacio(self):
        resultado = self.cargar(self._con_problema((22222222, 2, "A", "B", None, "x", "Director", "sin-arroba")))
        self.assertEqual(resultado.problemas, [(3, "correo vacío o inválido")])
        resultado = self.cargar(self._con_problema((None, None, "A", "B", None, "x", "Director", "x@lsmb.cl")))
        self.assertEqual(resultado.problemas[0][0], 3)

    def test_falta_nombre(self):
        resultado = self.cargar(self._con_problema((22222222, 2, None, "B", None, "x", "Director", "x@lsmb.cl")))
        self.assertEqual(resultado.problemas, [(3, "falta el nombre o el apellido paterno")])

    def test_repetidos_en_la_planilla(self):
        mismo_correo = (22222222, 2, "A", "B", None, "x", "Director", "DIRECTOR@lsmb.cl")
        mismo_run = (12345678, 5, "A", "B", None, "x", "Director", "otro@lsmb.cl")
        self.assertEqual(self.cargar(self._con_problema(mismo_correo)).problemas[0][0], 3)
        self.assertIn("repetido", self.cargar(self._con_problema(mismo_run)).problemas[0][1])

    def test_conflicto_con_un_funcionario_existente(self):
        cargo = Cargo.objects.create(nombre="C")
        Funcionario.objects.create(cargo=cargo, rut="99999999-9", nombre="Ya existe", email="director@lsmb.cl")
        resultado = self.cargar(self.planilla("rector"))
        self.assertEqual(len(resultado.problemas), 1)
        self.assertIn("ya existe en el sistema", resultado.problemas[0][1])

    def test_con_problemas_aplicar_no_guarda_nada(self):
        resultado = self.cargar(self._con_problema((22222222, 9, "A", "B", None, "x", "Director", "x@lsmb.cl")))
        self.assertFalse(resultado.aplicado)
        self.assertEqual((Funcionario.objects.count(), Cuenta.objects.count(), Rol.objects.count()), (0, 0, 0))

    def test_en_modo_prueba_los_problemas_se_informan_igual(self):
        resultado = self.cargar(
            self._con_problema((22222222, 9, "A", "B", None, "x", "Director", "x@lsmb.cl")), aplicar=False,
        )
        self.assertEqual(len(resultado.problemas), 1)
        self.assertEqual(resultado.funcionarios_nuevos, 2)


class ComandoTests(BaseAccesos):
    def _ejecutar(self, ruta, *opciones):
        salida = StringIO()
        call_command("crear_accesos", ruta, *opciones, stdout=salida)
        return salida.getvalue()

    def test_por_defecto_solo_informa(self):
        texto = self._ejecutar(self.planilla(*PERSONAS))
        self.assertIn("PRUEBA: no se guardó nada", texto)
        self.assertIn("Asistente Social -> Trabajadora social / Trabajadora social (1)", texto)
        self.assertIn("Cuentas nuevas: 7", texto)
        self.assertIn("--aplicar", texto)
        self.assertEqual(Funcionario.objects.count(), 0)

    def test_aplicar_guarda(self):
        texto = self._ejecutar(self.planilla(*PERSONAS), "--aplicar")
        self.assertIn("APLICADO", texto)
        self.assertEqual(Funcionario.objects.count(), 7)

    def test_no_imprime_datos_personales(self):
        texto = self._ejecutar(self.planilla(*PERSONAS))
        for dato in ("lsmb.cl", "12345678", "Fuente", "Muñoz"):
            self.assertNotIn(dato, texto)

    def test_con_problemas_y_aplicar_falla_sin_guardar(self):
        ruta = _crear_planilla(self.carpeta, [PERSONAS["rector"], (22222222, 9, "A", "B", None, "x", "D", "x@lsmb.cl")])
        with self.assertRaisesMessage(CommandError, "No se guardó nada"):
            self._ejecutar(ruta, "--aplicar")
        self.assertEqual(Funcionario.objects.count(), 0)

    def test_planilla_invalida(self):
        with self.assertRaises(CommandError):
            self._ejecutar(os.path.join(self.carpeta, "no_existe.xlsx"))


class PrimerLoginTests(BaseAccesos):
    def claims(self, correo, sub="sub-1"):
        return {"email": correo, "email_verified": True, "sub": sub, "given_name": "X", "family_name": "Y"}

    def test_quien_esta_en_la_planilla_entra_y_quien_no_esta_no(self):
        self.cargar(self.planilla("docente"))
        backend = GoogleAccountBackend()
        usuario = backend.authenticate(None, google_claims=self.claims("Docente@lsmb.cl"))
        self.assertIsNotNone(usuario)
        cuenta = Cuenta.objects.get()
        cuenta.refresh_from_db()
        self.assertEqual((cuenta.usuario, cuenta.google_sub), (usuario, "sub-1"))
        self.assertIsNone(backend.authenticate(None, google_claims=self.claims("otro@lsmb.cl", sub="sub-2")))


class VariantesDeFuncionTests(SimpleTestCase):
    def test_variantes_escritas_a_mano_dan_el_mismo_rol(self):
        casos = {
            "Rector": ("Director", "DIRECTORA "),
            "Trabajadora social": ("Asistente Social ", "Trabajadora social", "trabajador social"),
            "Administrador": ("informatico", "Informática"),
            "Profesor": ("Docente PIE", "docente matematica ", "Profesora de inglés", "profesor"),
            "Funcionario": ("inspectora internado", "Profesionales PIE", "asistente de aula", "Auxiliar "),
        }
        for rol, funciones in casos.items():
            for funcion in funciones:
                with self.subTest(funcion=funcion):
                    self.assertEqual(clasificar(funcion)[1], rol)
