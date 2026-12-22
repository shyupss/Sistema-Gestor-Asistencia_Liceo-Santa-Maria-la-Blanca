"""Cuentas desde Administración → Accesos → Cuentas: servicio, pantallas, funcionario con cuenta y protecciones."""
import itertools
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils.formats import date_format
from django.utils.html import escape
from django.utils.timezone import localtime

from administracion.forms_cuentas import FuncionarioConCuentaForm, FuncionarioEdicionForm
from administracion.services import cuentas as servicio
from administracion.services.admin_sistema import ROL_ADMIN, RUT_ADMIN
from alertas.models import Cargo, Cuenta, Funcionario, Permiso, Rol, RolPermiso
from alertas.services import ver_como
from inicio.backends import GoogleAccountBackend, usuario_tiene_acceso
from inicio.test_utils import autenticar_funcionario, crear_funcionario_autenticado

GESTIONAR = "gestionar_accesos"
CARGAR = "cargar_datos"
REVISAR = "revisar_alertas"


class Base(TestCase):
    def setUp(self):
        self.cargo = Cargo.objects.create(nombre="Cargo de prueba")
        self._n = itertools.count(1)
        self.rol_gestor = self._rol("Gestores", GESTIONAR)
        self.rol_comun = self._rol("Comun", REVISAR)
        self.rol_otro = self._rol("Otro")

    def _rol(self, nombre, *codigos):
        rol = Rol.objects.create(nombre=nombre, alcance=Rol.ALCANCE_TODOS)
        for codigo in codigos:
            RolPermiso.objects.create(rol=rol, permiso=Permiso.objects.get(codigo=codigo))
        return rol

    def _funcionario(self, activo=True, cargo=None, rut=None, email=None, nombre=None):
        n = next(self._n)
        return Funcionario.objects.create(
            cargo=cargo or self.cargo, rut=rut or f"{n}0000000-{n}", nombre=nombre or f"Funcionario {n}",
            email=email or f"f{n}@liceo.cl", activo=activo,
        )

    def _cuenta(self, rol=None, activa=True, funcionario_activo=True, **datos):
        funcionario = self._funcionario(activo=funcionario_activo, **datos)
        return Cuenta.objects.create(funcionario=funcionario, rol=rol or self.rol_comun, activo=activa)

    def _cuenta_del_sistema(self):
        rol = self._rol(ROL_ADMIN, GESTIONAR, CARGAR)
        funcionario = self._funcionario(rut=RUT_ADMIN, nombre="Administrador del sistema", email="asistencia@lsmb.cl")
        return Cuenta.objects.create(funcionario=funcionario, rol=rol)


class RolesAsignablesTests(Base):
    def test_se_excluye_el_rol_del_sistema_sin_importar_mayusculas_ni_espacios(self):
        self._rol(ROL_ADMIN)
        self._rol(f"  {ROL_ADMIN.upper()}")
        nombres = [rol.nombre for rol in servicio.roles_asignables()]
        self.assertEqual(nombres, ["Comun", "Gestores", "Otro"])

    def test_el_rol_sugerido_es_el_del_cargo_si_se_puede_asignar(self):
        self.cargo.rol_por_defecto = self.rol_comun
        self.cargo.save()
        self.assertEqual(servicio.rol_sugerido(self.cargo), self.rol_comun)

    def test_sin_rol_por_defecto_no_hay_sugerencia(self):
        self.assertIsNone(servicio.rol_sugerido(self.cargo))

    def test_el_rol_del_sistema_nunca_se_sugiere(self):
        self.cargo.rol_por_defecto = self._rol(ROL_ADMIN)
        self.cargo.save()
        self.assertIsNone(servicio.rol_sugerido(self.cargo))


class CrearCuentaTests(Base):
    def test_crea_la_cuenta_activa_con_el_rol_y_sin_ingreso_previo(self):
        funcionario = self._funcionario()
        cuenta = servicio.crear_cuenta(funcionario, self.rol_comun)
        cuenta.refresh_from_db()
        self.assertEqual((cuenta.funcionario, cuenta.rol, cuenta.activo), (funcionario, self.rol_comun, True))
        self.assertIsNone(cuenta.usuario)
        self.assertIsNone(cuenta.google_sub)
        self.assertEqual(Cuenta.objects.filter(funcionario=funcionario).count(), 1)

    def test_un_funcionario_inactivo_no_recibe_cuenta(self):
        funcionario = self._funcionario(activo=False)
        with self.assertRaisesMessage(servicio.CuentaError, "inactivo"):
            servicio.crear_cuenta(funcionario, self.rol_comun)
        self.assertFalse(Cuenta.objects.filter(funcionario=funcionario).exists())

    def test_no_se_crea_una_segunda_cuenta_ni_se_toca_la_que_existe(self):
        cuenta = self._cuenta(self.rol_comun)
        with self.assertRaisesMessage(servicio.CuentaError, "ya tiene una cuenta"):
            servicio.crear_cuenta(cuenta.funcionario, self.rol_otro)
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.rol, self.rol_comun)
        self.assertEqual(Cuenta.objects.filter(funcionario=cuenta.funcionario).count(), 1)

    def test_el_rol_del_sistema_no_se_puede_dar(self):
        funcionario = self._funcionario()
        with self.assertRaises(servicio.CuentaError) as contexto:
            servicio.crear_cuenta(funcionario, self._rol(ROL_ADMIN))
        self.assertEqual(str(contexto.exception), servicio.MENSAJE_ROL_RESERVADO)
        self.assertFalse(Cuenta.objects.filter(funcionario=funcionario).exists())

    def test_el_funcionario_reservado_del_sistema_no_recibe_una_cuenta_normal(self):
        funcionario = self._funcionario(rut=RUT_ADMIN)
        with self.assertRaises(servicio.CuentaError) as contexto:
            servicio.crear_cuenta(funcionario, self.rol_comun)
        self.assertEqual(str(contexto.exception), servicio.MENSAJE_CUENTA_DEL_SISTEMA)
        self.assertFalse(Cuenta.objects.filter(funcionario=funcionario).exists())

    def test_una_carrera_que_choca_con_la_unicidad_da_un_error_claro(self):
        funcionario = self._funcionario()
        with mock.patch.object(Cuenta.objects, "create", side_effect=IntegrityError):
            with self.assertRaisesMessage(servicio.CuentaError, "ya tiene una cuenta"):
                servicio.crear_cuenta(funcionario, self.rol_comun)

    def test_la_cuenta_creada_sirve_para_entrar_con_google(self):
        funcionario = self._funcionario(email="nueva.persona@liceo.cl")
        servicio.crear_cuenta(funcionario, self.rol_comun)
        usuario = GoogleAccountBackend().authenticate(
            None, google_claims={"email": "Nueva.Persona@liceo.cl", "sub": "sub-nueva", "email_verified": True},
        )
        self.assertIsNotNone(usuario)
        self.assertEqual(usuario.cuenta.funcionario, funcionario)


class CambiarRolTests(Base):
    def test_cambia_el_rol_y_lo_guarda(self):
        cuenta = self._cuenta(self.rol_comun)
        self.assertTrue(servicio.cambiar_rol(cuenta, self.rol_otro))
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.rol, self.rol_otro)

    def test_el_mismo_rol_no_cambia_nada(self):
        cuenta = self._cuenta(self.rol_comun)
        self.assertFalse(servicio.cambiar_rol(cuenta, self.rol_comun))
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.rol, self.rol_comun)

    def test_no_se_da_el_rol_del_sistema(self):
        cuenta = self._cuenta(self.rol_comun)
        with self.assertRaises(servicio.CuentaError) as contexto:
            servicio.cambiar_rol(cuenta, self._rol(ROL_ADMIN))
        self.assertEqual(str(contexto.exception), servicio.MENSAJE_ROL_RESERVADO)
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.rol, self.rol_comun)

    def test_la_cuenta_del_sistema_no_se_cambia(self):
        cuenta = self._cuenta_del_sistema()
        with self.assertRaises(servicio.CuentaError) as contexto:
            servicio.cambiar_rol(cuenta, self.rol_otro)
        self.assertEqual(str(contexto.exception), servicio.MENSAJE_CUENTA_DEL_SISTEMA)
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.rol.nombre, ROL_ADMIN)

    def test_la_cuenta_del_funcionario_reservado_tampoco_aunque_tenga_otro_rol(self):
        cuenta = self._cuenta(self.rol_comun, rut=RUT_ADMIN)
        with self.assertRaises(servicio.CuentaError):
            servicio.cambiar_rol(cuenta, self.rol_otro)
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.rol, self.rol_comun)

    def test_la_cuenta_con_el_rol_del_sistema_tampoco_aunque_el_rut_sea_otro(self):
        cuenta = self._cuenta(self._rol(ROL_ADMIN))
        with self.assertRaises(servicio.CuentaError) as contexto:
            servicio.cambiar_rol(cuenta, self.rol_otro)
        self.assertEqual(str(contexto.exception), servicio.MENSAJE_CUENTA_DEL_SISTEMA)
        with self.assertRaises(servicio.CuentaError):
            servicio.cambiar_activo(cuenta, False)
        cuenta.refresh_from_db()
        self.assertEqual((cuenta.rol.nombre, cuenta.activo), (ROL_ADMIN, True))

    def test_nadie_cambia_su_propio_rol(self):
        cuenta = self._cuenta(self.rol_comun)
        with self.assertRaises(servicio.CuentaError) as contexto:
            servicio.cambiar_rol(cuenta, self.rol_otro, por=cuenta.funcionario)
        self.assertEqual(str(contexto.exception), servicio.MENSAJE_CUENTA_PROPIA)
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.rol, self.rol_comun)

    def test_otra_persona_si_puede_cambiarlo(self):
        cuenta = self._cuenta(self.rol_comun)
        otra = self._cuenta(self.rol_gestor)
        self.assertTrue(servicio.cambiar_rol(cuenta, self.rol_otro, por=otra.funcionario))

    def test_la_ultima_cuenta_con_gestionar_accesos_no_pierde_el_permiso(self):
        cuenta = self._cuenta(self.rol_gestor)
        with self.assertRaises(servicio.CuentaError) as contexto:
            servicio.cambiar_rol(cuenta, self.rol_comun)
        self.assertEqual(str(contexto.exception), servicio.MENSAJE_ULTIMO_GESTOR)
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.rol, self.rol_gestor)

    def test_con_otra_cuenta_gestora_activa_si_se_puede(self):
        cuenta = self._cuenta(self.rol_gestor)
        self._cuenta(self.rol_gestor)
        self.assertTrue(servicio.cambiar_rol(cuenta, self.rol_comun))

    def test_una_cuenta_gestora_desactivada_no_cuenta_como_otra(self):
        cuenta = self._cuenta(self.rol_gestor)
        self._cuenta(self.rol_gestor, activa=False)
        with self.assertRaises(servicio.CuentaError):
            servicio.cambiar_rol(cuenta, self.rol_comun)

    def test_una_cuenta_gestora_de_un_funcionario_inactivo_no_cuenta_como_otra(self):
        cuenta = self._cuenta(self.rol_gestor)
        self._cuenta(self.rol_gestor, funcionario_activo=False)
        with self.assertRaises(servicio.CuentaError):
            servicio.cambiar_rol(cuenta, self.rol_comun)

    def test_pasar_a_otro_rol_que_tambien_gestiona_esta_bien(self):
        cuenta = self._cuenta(self.rol_gestor)
        otro_gestor = self._rol("Otros gestores", GESTIONAR)
        self.assertTrue(servicio.cambiar_rol(cuenta, otro_gestor))

    def test_una_cuenta_que_ya_no_gestionaba_se_cambia_sin_restricciones(self):
        desactivada = self._cuenta(self.rol_gestor, activa=False)
        self.assertTrue(servicio.cambiar_rol(desactivada, self.rol_comun))
        de_inactivo = self._cuenta(self.rol_gestor, funcionario_activo=False)
        self.assertTrue(servicio.cambiar_rol(de_inactivo, self.rol_comun))


class CambiarActivoTests(Base):
    def test_desactiva_y_activa(self):
        cuenta = self._cuenta(self.rol_comun)
        self.assertTrue(servicio.cambiar_activo(cuenta, False))
        cuenta.refresh_from_db()
        self.assertFalse(cuenta.activo)
        self.assertTrue(servicio.cambiar_activo(cuenta, True))
        cuenta.refresh_from_db()
        self.assertTrue(cuenta.activo)

    def test_si_ya_estaba_asi_no_hace_nada(self):
        cuenta = self._cuenta(self.rol_comun)
        self.assertFalse(servicio.cambiar_activo(cuenta, True))
        inactiva = self._cuenta(self.rol_comun, activa=False)
        self.assertFalse(servicio.cambiar_activo(inactiva, False))

    def test_no_se_activa_la_cuenta_de_un_funcionario_inactivo(self):
        cuenta = self._cuenta(self.rol_comun, activa=False, funcionario_activo=False)
        with self.assertRaisesMessage(servicio.CuentaError, "inactivo"):
            servicio.cambiar_activo(cuenta, True)
        cuenta.refresh_from_db()
        self.assertFalse(cuenta.activo)

    def test_la_cuenta_del_sistema_no_se_desactiva(self):
        cuenta = self._cuenta_del_sistema()
        with self.assertRaises(servicio.CuentaError) as contexto:
            servicio.cambiar_activo(cuenta, False)
        self.assertEqual(str(contexto.exception), servicio.MENSAJE_CUENTA_DEL_SISTEMA)
        cuenta.refresh_from_db()
        self.assertTrue(cuenta.activo)

    def test_nadie_desactiva_su_propia_cuenta(self):
        cuenta = self._cuenta(self.rol_comun)
        with self.assertRaises(servicio.CuentaError) as contexto:
            servicio.cambiar_activo(cuenta, False, por=cuenta.funcionario)
        self.assertEqual(str(contexto.exception), servicio.MENSAJE_CUENTA_PROPIA)
        cuenta.refresh_from_db()
        self.assertTrue(cuenta.activo)

    def test_la_ultima_cuenta_con_gestionar_accesos_no_se_desactiva(self):
        cuenta = self._cuenta(self.rol_gestor)
        with self.assertRaises(servicio.CuentaError) as contexto:
            servicio.cambiar_activo(cuenta, False)
        self.assertEqual(str(contexto.exception), servicio.MENSAJE_ULTIMO_GESTOR)
        cuenta.refresh_from_db()
        self.assertTrue(cuenta.activo)

    def test_con_otra_cuenta_gestora_activa_si_se_desactiva(self):
        cuenta = self._cuenta(self.rol_gestor)
        self._cuenta(self.rol_gestor)
        self.assertTrue(servicio.cambiar_activo(cuenta, False))

    def test_activar_nunca_falla_por_las_cuentas_gestoras(self):
        cuenta = self._cuenta(self.rol_gestor, activa=False)
        self.assertTrue(servicio.cambiar_activo(cuenta, True))

    def test_desactivar_una_cuenta_corta_el_acceso_al_instante(self):
        cuenta = self._cuenta(self.rol_comun)
        usuario = autenticar_funcionario(Client(), cuenta.funcionario)
        usuario.refresh_from_db()
        self.assertTrue(usuario_tiene_acceso(get_user_model().objects.get(pk=usuario.pk)))
        servicio.cambiar_activo(cuenta, False)
        self.assertFalse(usuario_tiene_acceso(get_user_model().objects.get(pk=usuario.pk)))
        usuario = GoogleAccountBackend().authenticate(
            None, google_claims={"email": cuenta.funcionario.email, "sub": "otro", "email_verified": True},
        )
        self.assertIsNone(usuario)


class DesactivarFuncionarioTests(Base):
    def test_la_ultima_gestora_no_se_puede_dejar_sin_funcionario_activo(self):
        cuenta = self._cuenta(self.rol_gestor)
        with self.assertRaises(servicio.CuentaError):
            servicio.proteger_desactivar_funcionario(cuenta.funcionario)

    def test_con_otra_gestora_se_puede(self):
        cuenta = self._cuenta(self.rol_gestor)
        self._cuenta(self.rol_gestor)
        servicio.proteger_desactivar_funcionario(cuenta.funcionario)

    def test_quien_no_gestiona_o_no_tiene_cuenta_se_puede_desactivar(self):
        servicio.proteger_desactivar_funcionario(self._cuenta(self.rol_comun).funcionario)
        servicio.proteger_desactivar_funcionario(self._funcionario())
        servicio.proteger_desactivar_funcionario(self._cuenta(self.rol_gestor, activa=False).funcionario)


class ListaServicioTests(Base):
    def setUp(self):
        super().setUp()
        self.ana = self._cuenta(self.rol_comun, nombre="Ana", rut="11111111-1", email="ana@liceo.cl")
        self.beto = self._cuenta(self.rol_otro, activa=False, nombre="Beto", rut="22222222-2", email="beto@liceo.cl")
        self.carla = self._funcionario(nombre="Carla", rut="33333333-3", email="carla@liceo.cl")
        self.sistema = self._cuenta_del_sistema()

    def _nombres(self, texto="", filtro=""):
        return [fila.funcionario.nombre for fila in servicio.filas_para_listar(texto, filtro)]

    def test_lista_a_todos_por_nombre_con_o_sin_cuenta(self):
        self.assertEqual(self._nombres(), ["Administrador del sistema", "Ana", "Beto", "Carla"])
        filas = {fila.funcionario.nombre: fila for fila in servicio.filas_para_listar()}
        self.assertEqual(filas["Ana"].cuenta, self.ana)
        self.assertIsNone(filas["Carla"].cuenta)

    def test_marca_la_cuenta_del_sistema(self):
        filas = {fila.funcionario.nombre: fila for fila in servicio.filas_para_listar()}
        self.assertTrue(filas["Administrador del sistema"].del_sistema)
        self.assertFalse(filas["Ana"].del_sistema)
        self.assertFalse(filas["Carla"].del_sistema)

    def _del_sistema(self):
        filas = {fila.funcionario.nombre: fila for fila in servicio.filas_para_listar()}
        return filas["Administrador del sistema"].del_sistema

    def test_se_marca_por_el_rol_aunque_el_rut_sea_otro(self):
        Funcionario.objects.filter(nombre="Administrador del sistema").update(rut="9999999-9")
        self.assertTrue(self._del_sistema())

    def test_se_marca_por_el_rut_reservado_aunque_el_rol_sea_otro(self):
        Cuenta.objects.filter(funcionario__nombre="Administrador del sistema").update(rol=self.rol_comun)
        self.assertTrue(self._del_sistema())

    def test_sin_el_rol_ni_el_rut_reservados_no_se_marca(self):
        Cuenta.objects.filter(funcionario__nombre="Administrador del sistema").update(rol=self.rol_comun)
        Funcionario.objects.filter(nombre="Administrador del sistema").update(rut="9999999-9")
        self.assertFalse(self._del_sistema())

    def test_filtros(self):
        self.assertEqual(self._nombres(filtro="con_cuenta"), ["Administrador del sistema", "Ana", "Beto"])
        self.assertEqual(self._nombres(filtro="sin_cuenta"), ["Carla"])
        self.assertEqual(self._nombres(filtro="desactivadas"), ["Beto"])
        self.assertEqual(self._nombres(filtro="algo raro"), ["Administrador del sistema", "Ana", "Beto", "Carla"])

    def test_busqueda_por_nombre_rut_correo_cargo_y_rol(self):
        otro_cargo = Cargo.objects.create(nombre="Inspectoria")
        dani = self._cuenta(self.rol_otro, nombre="Dani", cargo=otro_cargo)
        self.assertEqual(self._nombres("ana"), ["Ana"])
        self.assertEqual(self._nombres("2222"), ["Beto"])
        self.assertEqual(self._nombres("carla@"), ["Carla"])
        self.assertEqual(self._nombres("inspecto"), ["Dani"])
        self.assertEqual(self._nombres("otro"), ["Beto", "Dani"])
        self.assertEqual(self._nombres("   ANA  "), ["Ana"])
        self.assertEqual(self._nombres("nada que coincida"), [])
        self.assertEqual(dani.rol, self.rol_otro)

    def test_la_busqueda_se_combina_con_el_filtro(self):
        self.assertEqual(self._nombres("a", "sin_cuenta"), ["Carla"])
        self.assertEqual(self._nombres("ana", "sin_cuenta"), [])

    def test_el_ultimo_ingreso_sale_del_usuario(self):
        self.assertIsNone(servicio.filas_para_listar("ana")[0].ultimo_ingreso)
        usuario = autenticar_funcionario(Client(), self.ana.funcionario)
        usuario.refresh_from_db()
        self.assertIsNotNone(usuario.last_login)
        self.assertEqual(servicio.filas_para_listar("ana")[0].ultimo_ingreso, usuario.last_login)
        self.assertIsNone(servicio.filas_para_listar("carla")[0].ultimo_ingreso)
        self.assertIsNone(servicio.filas_para_listar("beto")[0].ultimo_ingreso)


class VistasBase(Base):
    def setUp(self):
        super().setUp()
        self.admin = crear_funcionario_autenticado(self.client, permisos=(GESTIONAR,))
        self.rol_sesion = Rol.objects.get(nombre="Rol de sesión de prueba")

    def _mensajes(self, respuesta):
        return [str(mensaje) for mensaje in respuesta.context["messages"]]


class ListaVistaTests(VistasBase):
    def test_lista_funcionarios_con_su_estado_y_acciones(self):
        con = self._cuenta(self.rol_comun, nombre="Con Cuenta")
        desactivada = self._cuenta(self.rol_otro, activa=False, nombre="Desactivada")
        sin = self._funcionario(nombre="Sin Cuenta")
        inactivo = self._funcionario(nombre="Inactivo", activo=False)
        respuesta = self.client.get(reverse("cuentas"))
        self.assertEqual(respuesta.status_code, 200)
        for nombre in ("Con Cuenta", "Desactivada", "Sin Cuenta", "Inactivo"):
            self.assertContains(respuesta, nombre)
        self.assertContains(respuesta, reverse("cambiar_rol_cuenta", args=[con.pk]))
        self.assertContains(respuesta, reverse("desactivar_cuenta", args=[con.pk]))
        self.assertNotContains(respuesta, reverse("activar_cuenta", args=[con.pk]))
        self.assertContains(respuesta, reverse("activar_cuenta", args=[desactivada.pk]))
        self.assertNotContains(respuesta, reverse("desactivar_cuenta", args=[desactivada.pk]))
        self.assertContains(respuesta, reverse("crear_cuenta", args=[sin.pk]))
        self.assertNotContains(respuesta, reverse("crear_cuenta", args=[inactivo.pk]))
        self.assertContains(respuesta, "Actívalo en Funcionarios")
        self.assertContains(respuesta, "Sin cuenta")
        self.assertContains(respuesta, "Desactivada")
        self.assertContains(respuesta, "Aún no ha entrado")

    def test_muestra_la_fecha_del_ultimo_ingreso(self):
        cuenta = self._cuenta(self.rol_comun, nombre="Con Ingreso")
        usuario = autenticar_funcionario(Client(), cuenta.funcionario)
        usuario.refresh_from_db()
        respuesta = self.client.get(reverse("cuentas"), {"q": "Con Ingreso"})
        self.assertContains(respuesta, date_format(localtime(usuario.last_login), "d-m-Y H:i"))
        self.assertNotContains(respuesta, "Aún no ha entrado")

    def test_la_cuenta_propia_y_la_del_sistema_no_ofrecen_cambios(self):
        sistema = self._cuenta_del_sistema()
        respuesta = self.client.get(reverse("cuentas"))
        propia = self.admin.cuenta
        self.assertContains(respuesta, "Es tu cuenta")
        self.assertContains(respuesta, "Lo mantiene el sistema")
        self.assertContains(respuesta, "Del sistema")
        for cuenta in (propia, sistema):
            for nombre in ("cambiar_rol_cuenta", "desactivar_cuenta", "activar_cuenta"):
                self.assertNotContains(respuesta, reverse(nombre, args=[cuenta.pk]))

    def test_busqueda_y_filtro(self):
        self._cuenta(self.rol_comun, nombre="Ana Torres")
        self._cuenta(self.rol_comun, nombre="Beto Rojas")
        self._funcionario(nombre="Carla Sin")
        respuesta = self.client.get(reverse("cuentas"), {"q": "torres"})
        self.assertContains(respuesta, "Ana Torres")
        self.assertNotContains(respuesta, "Beto Rojas")
        self.assertContains(respuesta, "Quitar filtros")
        respuesta = self.client.get(reverse("cuentas"), {"filtro": "sin_cuenta"})
        self.assertContains(respuesta, "Carla Sin")
        self.assertNotContains(respuesta, "Ana Torres")
        respuesta = self.client.get(reverse("cuentas"), {"q": "zzz"})
        self.assertContains(respuesta, "Ningún funcionario coincide")

    def test_un_filtro_invalido_se_ignora(self):
        self._funcionario(nombre="Visible")
        self._cuenta(self.rol_comun, nombre="Con cuenta")
        respuesta = self.client.get(reverse("cuentas"), {"filtro": "<script>"})
        self.assertContains(respuesta, "Visible")
        self.assertContains(respuesta, "Con cuenta")
        self.assertEqual(respuesta.context["filtro"], "")
        self.assertNotContains(respuesta, "&lt;script&gt;")

    def test_la_busqueda_tiene_un_largo_maximo(self):
        respuesta = self.client.get(reverse("cuentas"), {"q": "a" * 300})
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(len(respuesta.context["texto"]), 100)

    def test_las_acciones_conservan_la_busqueda_y_el_filtro(self):
        activa = self._cuenta(self.rol_comun, nombre="Ana Activa")
        desactivada = self._cuenta(self.rol_comun, activa=False, nombre="Ana Inactiva")
        respuesta = self.client.get(reverse("cuentas"), {"q": "ana", "filtro": "con_cuenta"})
        contenido = respuesta.content.decode()
        self.assertEqual(contenido.count('<input type="hidden" name="q" value="ana">'), 2)
        self.assertEqual(contenido.count('<input type="hidden" name="filtro" value="con_cuenta">'), 2)
        self.assertContains(respuesta, reverse("desactivar_cuenta", args=[activa.pk]))
        self.assertContains(respuesta, reverse("activar_cuenta", args=[desactivada.pk]))

    def test_los_textos_se_escapan(self):
        self._funcionario(nombre="<script>alert(1)</script>")
        respuesta = self.client.get(reverse("cuentas"), {"q": "<b>x</b>"})
        self.assertNotContains(respuesta, "<b>x</b>")
        respuesta = self.client.get(reverse("cuentas"))
        self.assertNotContains(respuesta, "<script>alert(1)</script>")
        self.assertContains(respuesta, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_el_enlace_a_nuevo_funcionario_solo_con_cargar_datos(self):
        self.assertNotContains(self.client.get(reverse("cuentas")), reverse("crear_funcionario"))
        RolPermiso.objects.create(rol=self.rol_sesion, permiso=Permiso.objects.get(codigo=CARGAR))
        self.assertContains(self.client.get(reverse("cuentas")), reverse("crear_funcionario"))

    def test_las_dos_pestanas_de_accesos_se_enlazan_entre_si(self):
        for nombre in ("accesos", "cuentas"):
            respuesta = self.client.get(reverse(nombre))
            self.assertContains(respuesta, reverse("accesos"))
            self.assertContains(respuesta, reverse("cuentas"))


class CrearCuentaVistaTests(VistasBase):
    def test_el_formulario_muestra_el_correo_y_sugiere_el_rol_del_cargo(self):
        self.cargo.rol_por_defecto = self.rol_comun
        self.cargo.save()
        funcionario = self._funcionario(email="persona@liceo.cl", nombre="Persona")
        respuesta = self.client.get(reverse("crear_cuenta", args=[funcionario.pk]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "persona@liceo.cl")
        self.assertContains(respuesta, "preseleccionado")
        self.assertEqual(respuesta.context["form"]["rol"].value(), self.rol_comun.pk)
        self.assertFalse(Cuenta.objects.filter(funcionario=funcionario).exists())

    def test_sin_rol_por_defecto_no_hay_nada_preseleccionado(self):
        funcionario = self._funcionario()
        respuesta = self.client.get(reverse("crear_cuenta", args=[funcionario.pk]))
        self.assertIsNone(respuesta.context["form"]["rol"].value())
        self.assertContains(respuesta, "no tiene un rol por defecto")

    def test_el_selector_no_ofrece_el_rol_del_sistema(self):
        self._rol(ROL_ADMIN)
        funcionario = self._funcionario()
        respuesta = self.client.get(reverse("crear_cuenta", args=[funcionario.pk]))
        self.assertContains(respuesta, "Comun")
        self.assertNotContains(respuesta, ROL_ADMIN)

    def test_crea_la_cuenta_con_el_rol_elegido(self):
        funcionario = self._funcionario(nombre="Persona", email="persona@liceo.cl")
        respuesta = self.client.post(reverse("crear_cuenta", args=[funcionario.pk]), {"rol": self.rol_otro.pk}, follow=True)
        cuenta = Cuenta.objects.get(funcionario=funcionario)
        self.assertEqual((cuenta.rol, cuenta.activo), (self.rol_otro, True))
        self.assertRedirects(respuesta, reverse("cuentas"))
        mensajes = " ".join(self._mensajes(respuesta))
        self.assertIn("Cuenta creada para Persona", mensajes)
        self.assertIn("Otro", mensajes)
        self.assertIn("persona@liceo.cl", mensajes)

    def test_sin_rol_no_crea_nada(self):
        funcionario = self._funcionario()
        respuesta = self.client.post(reverse("crear_cuenta", args=[funcionario.pk]), {})
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Elige un rol")
        self.assertFalse(Cuenta.objects.filter(funcionario=funcionario).exists())

    def test_el_rol_del_sistema_y_los_inexistentes_se_rechazan(self):
        funcionario = self._funcionario()
        sistema = self._rol(ROL_ADMIN)
        for rol_id in (sistema.pk, 999999, "abc"):
            with self.subTest(rol=rol_id):
                respuesta = self.client.post(reverse("crear_cuenta", args=[funcionario.pk]), {"rol": rol_id})
                self.assertEqual(respuesta.status_code, 200)
                self.assertFalse(Cuenta.objects.filter(funcionario=funcionario).exists())

    def test_un_funcionario_que_ya_tiene_cuenta_se_redirige_sin_cambios(self):
        cuenta = self._cuenta(self.rol_comun)
        respuesta = self.client.post(reverse("crear_cuenta", args=[cuenta.funcionario.pk]), {"rol": self.rol_otro.pk}, follow=True)
        self.assertRedirects(respuesta, reverse("cuentas"))
        self.assertIn("ya tiene una cuenta", " ".join(self._mensajes(respuesta)))
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.rol, self.rol_comun)

    def test_un_funcionario_inactivo_se_redirige_sin_crear_nada(self):
        funcionario = self._funcionario(activo=False)
        for metodo in ("get", "post"):
            with self.subTest(metodo=metodo):
                respuesta = getattr(self.client, metodo)(
                    reverse("crear_cuenta", args=[funcionario.pk]), *([{"rol": self.rol_comun.pk}] if metodo == "post" else []),
                    follow=True,
                )
                self.assertRedirects(respuesta, reverse("cuentas"))
                self.assertIn("inactivo", " ".join(self._mensajes(respuesta)))
        self.assertFalse(Cuenta.objects.filter(funcionario=funcionario).exists())

    def test_un_funcionario_inexistente_da_404(self):
        self.assertEqual(self.client.get(reverse("crear_cuenta", args=[999999])).status_code, 404)
        self.assertEqual(self.client.post(reverse("crear_cuenta", args=[999999]), {"rol": self.rol_comun.pk}).status_code, 404)

    def test_un_error_del_servicio_se_muestra_sin_crear_nada(self):
        funcionario = self._funcionario(rut=RUT_ADMIN)
        respuesta = self.client.post(reverse("crear_cuenta", args=[funcionario.pk]), {"rol": self.rol_comun.pk})
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "la mantiene el sistema")
        self.assertFalse(Cuenta.objects.filter(funcionario=funcionario).exists())


class CambiarRolVistaTests(VistasBase):
    def test_el_formulario_muestra_el_rol_actual(self):
        cuenta = self._cuenta(self.rol_comun, nombre="Persona")
        respuesta = self.client.get(reverse("cambiar_rol_cuenta", args=[cuenta.pk]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["form"]["rol"].value(), self.rol_comun.pk)
        self.assertContains(respuesta, "Rol actual")
        self.assertContains(respuesta, "Persona")

    def test_un_rol_invalido_muestra_el_error_en_el_selector(self):
        cuenta = self._cuenta(self.rol_comun, nombre="Persona")
        respuesta = self.client.post(reverse("cambiar_rol_cuenta", args=[cuenta.pk]), {"rol": "999999"})
        self.assertEqual(respuesta.status_code, 200)
        errores = respuesta.context["form"].errors["rol"]
        self.assertTrue(errores)
        self.assertContains(respuesta, escape(errores[0]))
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.rol, self.rol_comun)

    def test_cambia_el_rol(self):
        cuenta = self._cuenta(self.rol_comun, nombre="Persona")
        respuesta = self.client.post(reverse("cambiar_rol_cuenta", args=[cuenta.pk]), {"rol": self.rol_otro.pk}, follow=True)
        self.assertRedirects(respuesta, reverse("cuentas"))
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.rol, self.rol_otro)
        self.assertIn("Persona ahora tiene el rol «Otro»", " ".join(self._mensajes(respuesta)))

    def test_el_mismo_rol_avisa_que_no_hubo_cambios(self):
        cuenta = self._cuenta(self.rol_comun)
        respuesta = self.client.post(reverse("cambiar_rol_cuenta", args=[cuenta.pk]), {"rol": self.rol_comun.pk}, follow=True)
        self.assertIn("no hubo cambios", " ".join(self._mensajes(respuesta)))

    def test_el_rol_del_sistema_no_se_puede_elegir(self):
        cuenta = self._cuenta(self.rol_comun)
        sistema = self._rol(ROL_ADMIN)
        respuesta = self.client.post(reverse("cambiar_rol_cuenta", args=[cuenta.pk]), {"rol": sistema.pk})
        self.assertEqual(respuesta.status_code, 200)
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.rol, self.rol_comun)

    def test_la_cuenta_propia_no_se_cambia(self):
        propia = self.admin.cuenta
        for metodo, datos in (("get", None), ("post", {"rol": self.rol_otro.pk})):
            with self.subTest(metodo=metodo):
                respuesta = getattr(self.client, metodo)(reverse("cambiar_rol_cuenta", args=[propia.pk]), *([datos] if datos else []))
                if metodo == "post":
                    self.assertContains(respuesta, servicio.MENSAJE_CUENTA_PROPIA)
        propia.refresh_from_db()
        self.assertEqual(propia.rol, self.rol_sesion)

    def test_la_cuenta_del_sistema_se_redirige_con_el_aviso(self):
        sistema = self._cuenta_del_sistema()
        for metodo in ("get", "post"):
            with self.subTest(metodo=metodo):
                respuesta = getattr(self.client, metodo)(
                    reverse("cambiar_rol_cuenta", args=[sistema.pk]), *([{"rol": self.rol_otro.pk}] if metodo == "post" else []),
                    follow=True,
                )
                self.assertRedirects(respuesta, reverse("cuentas"))
                self.assertIn(servicio.MENSAJE_CUENTA_DEL_SISTEMA, " ".join(self._mensajes(respuesta)))
        sistema.refresh_from_db()
        self.assertEqual(sistema.rol.nombre, ROL_ADMIN)

    def test_cuenta_inexistente_da_404(self):
        self.assertEqual(self.client.get(reverse("cambiar_rol_cuenta", args=[999999])).status_code, 404)

    def test_el_cambio_aplica_de_inmediato_a_los_permisos_de_la_persona(self):
        persona = self._cuenta(self.rol_otro)
        cliente = Client()
        autenticar_funcionario(cliente, persona.funcionario)
        self.assertEqual(cliente.get(reverse("cuentas")).status_code, 403)
        self.client.post(reverse("cambiar_rol_cuenta", args=[persona.pk]), {"rol": self.rol_gestor.pk})
        self.assertEqual(cliente.get(reverse("cuentas")).status_code, 200)


class ActivarDesactivarVistaTests(VistasBase):
    def test_solo_aceptan_post(self):
        cuenta = self._cuenta(self.rol_comun)
        for nombre in ("activar_cuenta", "desactivar_cuenta"):
            with self.subTest(vista=nombre):
                self.assertEqual(self.client.get(reverse(nombre, args=[cuenta.pk])).status_code, 405)
        cuenta.refresh_from_db()
        self.assertTrue(cuenta.activo)

    def test_desactiva_y_activa(self):
        cuenta = self._cuenta(self.rol_comun, nombre="Persona")
        respuesta = self.client.post(reverse("desactivar_cuenta", args=[cuenta.pk]), follow=True)
        cuenta.refresh_from_db()
        self.assertFalse(cuenta.activo)
        self.assertIn("Cuenta de Persona desactivada", " ".join(self._mensajes(respuesta)))
        respuesta = self.client.post(reverse("activar_cuenta", args=[cuenta.pk]), follow=True)
        cuenta.refresh_from_db()
        self.assertTrue(cuenta.activo)
        self.assertIn("Cuenta de Persona activada", " ".join(self._mensajes(respuesta)))

    def test_si_ya_estaba_asi_lo_avisa(self):
        cuenta = self._cuenta(self.rol_comun, nombre="Persona")
        respuesta = self.client.post(reverse("activar_cuenta", args=[cuenta.pk]), follow=True)
        self.assertIn("ya estaba activa", " ".join(self._mensajes(respuesta)))
        inactiva = self._cuenta(self.rol_comun, activa=False, nombre="Otra")
        respuesta = self.client.post(reverse("desactivar_cuenta", args=[inactiva.pk]), follow=True)
        self.assertIn("ya estaba desactivada", " ".join(self._mensajes(respuesta)))

    def test_vuelve_a_la_lista_con_la_busqueda_y_el_filtro(self):
        cuenta = self._cuenta(self.rol_comun)
        respuesta = self.client.post(reverse("desactivar_cuenta", args=[cuenta.pk]), {"q": "ana", "filtro": "con_cuenta"})
        self.assertRedirects(respuesta, reverse("cuentas") + "?q=ana&filtro=con_cuenta", fetch_redirect_response=False)
        respuesta = self.client.post(reverse("activar_cuenta", args=[cuenta.pk]))
        self.assertRedirects(respuesta, reverse("cuentas"), fetch_redirect_response=False)

    def test_la_busqueda_que_vuelve_tiene_un_largo_maximo(self):
        cuenta = self._cuenta(self.rol_comun)
        respuesta = self.client.post(reverse("desactivar_cuenta", args=[cuenta.pk]), {"q": "a" * 300, "filtro": "b" * 300})
        self.assertEqual(respuesta["Location"], reverse("cuentas") + "?q=" + "a" * 100 + "&filtro=" + "b" * 100)

    def test_la_busqueda_que_vuelve_no_puede_salirse_de_la_aplicacion(self):
        cuenta = self._cuenta(self.rol_comun)
        respuesta = self.client.post(reverse("desactivar_cuenta", args=[cuenta.pk]), {"q": "//malo.example/x&y=1"})
        self.assertTrue(respuesta["Location"].startswith(reverse("cuentas") + "?"))
        self.assertNotIn("malo.example/x&y", respuesta["Location"])

    def test_la_cuenta_propia_y_la_del_sistema_se_rechazan(self):
        sistema = self._cuenta_del_sistema()
        for cuenta, mensaje in ((self.admin.cuenta, servicio.MENSAJE_CUENTA_PROPIA), (sistema, servicio.MENSAJE_CUENTA_DEL_SISTEMA)):
            with self.subTest(cuenta=cuenta.pk):
                respuesta = self.client.post(reverse("desactivar_cuenta", args=[cuenta.pk]), follow=True)
                self.assertIn(mensaje, " ".join(self._mensajes(respuesta)))
                cuenta.refresh_from_db()
                self.assertTrue(cuenta.activo)

    def test_cuenta_inexistente_da_404(self):
        for nombre in ("activar_cuenta", "desactivar_cuenta"):
            self.assertEqual(self.client.post(reverse(nombre, args=[999999])).status_code, 404)

    def test_la_persona_desactivada_ya_no_entra_y_al_activarla_vuelve(self):
        persona = self._cuenta(self.rol_gestor)
        cliente = Client()
        autenticar_funcionario(cliente, persona.funcionario)
        self.assertEqual(cliente.get(reverse("cuentas")).status_code, 200)
        self.client.post(reverse("desactivar_cuenta", args=[persona.pk]))
        self.assertNotEqual(cliente.get(reverse("cuentas")).status_code, 200)
        self.client.post(reverse("activar_cuenta", args=[persona.pk]))
        # Al perder el acceso se le cerró la sesión: tiene que volver a entrar con Google.
        self.assertNotEqual(cliente.get(reverse("cuentas")).status_code, 200)
        autenticar_funcionario(cliente, persona.funcionario)
        self.assertEqual(cliente.get(reverse("cuentas")).status_code, 200)

    def test_un_error_de_proteccion_se_muestra_y_no_cambia_nada(self):
        persona = self._cuenta(self.rol_comun, activa=False, funcionario_activo=False)
        respuesta = self.client.post(reverse("activar_cuenta", args=[persona.pk]), follow=True)
        self.assertIn("inactivo", " ".join(self._mensajes(respuesta)))
        persona.refresh_from_db()
        self.assertFalse(persona.activo)


class FuncionarioConCuentaTests(Base):
    def setUp(self):
        super().setUp()
        self.admin = crear_funcionario_autenticado(self.client, permisos=(CARGAR, GESTIONAR))
        self.cargo.rol_por_defecto = self.rol_comun
        self.cargo.save()

    def _datos(self, **cambios):
        datos = {
            "cargo": self.cargo.pk, "rut": "12345678-5", "nombre": "Persona Nueva",
            "email": "nueva@liceo.cl", "activo": "on",
        }
        datos.update(cambios)
        return datos

    def test_quien_gestiona_accesos_ve_las_opciones_de_cuenta(self):
        respuesta = self.client.get(reverse("crear_funcionario"))
        self.assertIsInstance(respuesta.context["form"], FuncionarioConCuentaForm)
        self.assertContains(respuesta, "Crear también su cuenta de acceso")
        self.assertContains(respuesta, "Rol de la cuenta")

    def test_el_selector_de_rol_no_ofrece_el_rol_del_sistema(self):
        self._rol(ROL_ADMIN)
        respuesta = self.client.get(reverse("crear_funcionario"))
        self.assertContains(respuesta, "Comun")
        self.assertNotContains(respuesta, ROL_ADMIN)

    def test_quien_solo_carga_datos_no_las_ve_ni_las_puede_forzar(self):
        cliente = Client()
        funcionario = self._funcionario()
        cuenta = Cuenta.objects.create(
            funcionario=funcionario, rol=self._rol("Solo cargar", CARGAR),
        )
        autenticar_funcionario(cliente, funcionario)
        respuesta = cliente.get(reverse("crear_funcionario"))
        self.assertNotIsInstance(respuesta.context["form"], FuncionarioConCuentaForm)
        self.assertNotContains(respuesta, "Crear también su cuenta de acceso")
        respuesta = cliente.post(reverse("crear_funcionario"), self._datos(crear_cuenta="on", rol=self.rol_otro.pk))
        self.assertEqual(respuesta.status_code, 302)
        nuevo = Funcionario.objects.get(rut="12345678-5")
        self.assertFalse(Cuenta.objects.filter(funcionario=nuevo).exists())
        self.assertEqual(cuenta.funcionario, funcionario)

    def test_crea_el_funcionario_y_su_cuenta_con_el_rol_elegido(self):
        respuesta = self.client.post(
            reverse("crear_funcionario"), self._datos(crear_cuenta="on", rol=self.rol_otro.pk), follow=True,
        )
        self.assertRedirects(respuesta, reverse("administracion"))
        nuevo = Funcionario.objects.get(rut="12345678-5")
        cuenta = Cuenta.objects.get(funcionario=nuevo)
        self.assertEqual((cuenta.rol, cuenta.activo), (self.rol_otro, True))
        mensajes = " ".join(str(m) for m in respuesta.context["messages"])
        self.assertIn("Persona Nueva creado exitosamente", mensajes)
        self.assertIn("«Otro»", mensajes)
        self.assertIn("nueva@liceo.cl", mensajes)

    def test_sin_rol_elegido_usa_el_del_cargo(self):
        self.client.post(reverse("crear_funcionario"), self._datos(crear_cuenta="on", rol=""))
        self.assertEqual(Cuenta.objects.get(funcionario__rut="12345678-5").rol, self.rol_comun)

    def test_sin_rol_y_sin_rol_por_defecto_no_se_crea_nada(self):
        self.cargo.rol_por_defecto = None
        self.cargo.save()
        respuesta = self.client.post(reverse("crear_funcionario"), self._datos(crear_cuenta="on", rol=""))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "el cargo no tiene un rol por defecto")
        self.assertFalse(Funcionario.objects.filter(rut="12345678-5").exists())

    def test_el_rol_por_defecto_del_sistema_no_se_usa(self):
        self.cargo.rol_por_defecto = self._rol(ROL_ADMIN)
        self.cargo.save()
        respuesta = self.client.post(reverse("crear_funcionario"), self._datos(crear_cuenta="on", rol=""))
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(Funcionario.objects.filter(rut="12345678-5").exists())

    def test_el_rol_del_sistema_no_se_puede_elegir(self):
        sistema = self._rol(ROL_ADMIN)
        respuesta = self.client.post(reverse("crear_funcionario"), self._datos(crear_cuenta="on", rol=sistema.pk))
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(Funcionario.objects.filter(rut="12345678-5").exists())

    def test_un_funcionario_inactivo_no_puede_tener_cuenta(self):
        datos = self._datos(crear_cuenta="on", rol=self.rol_otro.pk)
        del datos["activo"]
        respuesta = self.client.post(reverse("crear_funcionario"), datos)
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Un funcionario inactivo no puede tener cuenta")
        self.assertFalse(Funcionario.objects.filter(rut="12345678-5").exists())

    def test_sin_la_casilla_solo_se_crea_el_funcionario(self):
        respuesta = self.client.post(reverse("crear_funcionario"), self._datos(rol=self.rol_otro.pk), follow=True)
        nuevo = Funcionario.objects.get(rut="12345678-5")
        self.assertFalse(Cuenta.objects.filter(funcionario=nuevo).exists())
        self.assertNotIn("cuenta", " ".join(str(m) for m in respuesta.context["messages"]).lower())

    def test_un_dato_repetido_no_crea_ni_funcionario_ni_cuenta(self):
        self._funcionario(rut="12345678-5")
        antes = (Funcionario.objects.count(), Cuenta.objects.count())
        respuesta = self.client.post(reverse("crear_funcionario"), self._datos(crear_cuenta="on", rol=self.rol_otro.pk))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual((Funcionario.objects.count(), Cuenta.objects.count()), antes)

    def test_si_falla_la_cuenta_se_deshace_tambien_el_funcionario(self):
        with mock.patch(
            "administracion.forms_cuentas.servicio.crear_cuenta", side_effect=servicio.CuentaError("No se pudo"),
        ):
            respuesta = self.client.post(reverse("crear_funcionario"), self._datos(crear_cuenta="on", rol=self.rol_otro.pk))
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("No se pudo", " ".join(str(m) for m in respuesta.context["messages"]))
        self.assertFalse(Funcionario.objects.filter(rut="12345678-5").exists())

    def test_la_persona_creada_puede_entrar_con_su_correo(self):
        self.client.post(reverse("crear_funcionario"), self._datos(crear_cuenta="on", rol=self.rol_otro.pk))
        usuario = GoogleAccountBackend().authenticate(
            None, google_claims={"email": "nueva@liceo.cl", "sub": "sub-1", "email_verified": True},
        )
        self.assertIsNotNone(usuario)
        self.assertEqual(usuario.cuenta.rol, self.rol_otro)


class EditarFuncionarioTests(Base):
    def setUp(self):
        super().setUp()
        self.admin = crear_funcionario_autenticado(self.client, permisos=(CARGAR,))

    def _envio(self, funcionario, **cambios):
        datos = {
            "cargo": funcionario.cargo_id, "rut": funcionario.rut, "nombre": funcionario.nombre,
            "email": funcionario.email,
        }
        if funcionario.activo:
            datos["activo"] = "on"
        datos.update(cambios)
        return datos

    def _editar(self, funcionario, **cambios):
        return self.client.post(reverse("editar_funcionario", args=[funcionario.pk]), self._envio(funcionario, **cambios))

    def test_la_edicion_normal_sigue_funcionando(self):
        funcionario = self._cuenta(self.rol_comun).funcionario
        respuesta = self._editar(funcionario, nombre="Nombre nuevo", email="otro@liceo.cl")
        self.assertEqual(respuesta.status_code, 302)
        funcionario.refresh_from_db()
        self.assertEqual((funcionario.nombre, funcionario.email), ("Nombre nuevo", "otro@liceo.cl"))

    def test_el_formulario_de_edicion_es_el_protegido(self):
        funcionario = self._funcionario()
        respuesta = self.client.get(reverse("editar_funcionario", args=[funcionario.pk]))
        self.assertIsInstance(respuesta.context["form"], FuncionarioEdicionForm)
        self.assertNotContains(respuesta, "Crear también su cuenta de acceso")

    def test_el_funcionario_del_sistema_no_cambia_de_rut_correo_ni_estado(self):
        sistema = self._cuenta_del_sistema().funcionario
        casos = (
            {"rut": "99999999-9"},
            {"email": "otro@liceo.cl"},
            {"activo": ""},
        )
        for cambios in casos:
            with self.subTest(cambios=cambios):
                respuesta = self._editar(sistema, **cambios)
                self.assertEqual(respuesta.status_code, 200)
                self.assertContains(respuesta, "los mantiene el sistema")
        sistema.refresh_from_db()
        self.assertEqual((sistema.rut, sistema.email, sistema.activo), (RUT_ADMIN, "asistencia@lsmb.cl", True))

    def test_el_funcionario_del_sistema_si_puede_cambiar_su_nombre(self):
        sistema = self._cuenta_del_sistema().funcionario
        respuesta = self._editar(sistema, nombre="Administración")
        self.assertEqual(respuesta.status_code, 302)
        sistema.refresh_from_db()
        self.assertEqual(sistema.nombre, "Administración")

    def test_el_funcionario_con_el_rol_del_sistema_esta_protegido_aunque_su_rut_sea_otro(self):
        cuenta = self._cuenta(self._rol(ROL_ADMIN), email="admin2@liceo.cl")
        respuesta = self._editar(cuenta.funcionario, email="otro@liceo.cl")
        self.assertContains(respuesta, "los mantiene el sistema")
        cuenta.funcionario.refresh_from_db()
        self.assertEqual(cuenta.funcionario.email, "admin2@liceo.cl")

    def test_el_funcionario_reservado_por_rut_tambien_esta_protegido(self):
        reservado = self._cuenta(self.rol_comun, rut=RUT_ADMIN, email="reservado@liceo.cl").funcionario
        respuesta = self._editar(reservado, email="otro@liceo.cl")
        self.assertContains(respuesta, "los mantiene el sistema")
        reservado.refresh_from_db()
        self.assertEqual(reservado.email, "reservado@liceo.cl")

    def test_no_se_desactiva_a_la_ultima_cuenta_gestora(self):
        gestora = self._cuenta(self.rol_gestor).funcionario
        respuesta = self._editar(gestora, activo="")
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "última cuenta activa")
        gestora.refresh_from_db()
        self.assertTrue(gestora.activo)

    def test_con_otra_gestora_si_se_desactiva(self):
        gestora = self._cuenta(self.rol_gestor).funcionario
        self._cuenta(self.rol_gestor)
        self.assertEqual(self._editar(gestora, activo="").status_code, 302)
        gestora.refresh_from_db()
        self.assertFalse(gestora.activo)

    def test_se_desactiva_a_quien_no_gestiona_y_se_reactiva_sin_chequeos(self):
        comun = self._cuenta(self.rol_comun).funcionario
        self.assertEqual(self._editar(comun, activo="").status_code, 302)
        comun.refresh_from_db()
        self.assertFalse(comun.activo)
        gestora = self._cuenta(self.rol_gestor, funcionario_activo=False).funcionario
        self.assertEqual(self._editar(gestora, activo="on").status_code, 302)
        gestora.refresh_from_db()
        self.assertTrue(gestora.activo)

    def test_se_desactiva_a_un_funcionario_sin_cuenta(self):
        sin = self._funcionario()
        self.assertEqual(self._editar(sin, activo="").status_code, 302)


class SoloLecturaTests(VistasBase):
    def test_en_ver_como_se_puede_mirar_pero_no_cambiar(self):
        RolPermiso.objects.create(rol=self.rol_sesion, permiso=Permiso.objects.get(codigo=ver_como.PERMISO_VER_COMO))
        simulado = self._rol("Rol simulado", GESTIONAR)
        cuenta = self._cuenta(self.rol_comun)
        sin = self._funcionario()
        sesion = self.client.session
        sesion[ver_como.CLAVE_SESION] = {"rol_id": simulado.pk, "cursos": []}
        sesion.save()
        self.assertEqual(self.client.get(reverse("cuentas")).status_code, 200)
        self.assertEqual(self.client.get(reverse("cambiar_rol_cuenta", args=[cuenta.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("crear_cuenta", args=[sin.pk])).status_code, 200)
        casos = (
            (reverse("crear_cuenta", args=[sin.pk]), {"rol": self.rol_comun.pk}),
            (reverse("cambiar_rol_cuenta", args=[cuenta.pk]), {"rol": self.rol_otro.pk}),
            (reverse("desactivar_cuenta", args=[cuenta.pk]), {}),
            (reverse("activar_cuenta", args=[cuenta.pk]), {}),
        )
        for url, datos in casos:
            with self.subTest(url=url):
                respuesta = self.client.post(url, datos)
                self.assertEqual(respuesta.status_code, 403)
                self.assertIn("solo lectura", respuesta.content.decode())
        cuenta.refresh_from_db()
        self.assertEqual((cuenta.rol, cuenta.activo), (self.rol_comun, True))
        self.assertFalse(Cuenta.objects.filter(funcionario=sin).exists())
