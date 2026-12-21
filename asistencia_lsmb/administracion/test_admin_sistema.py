"""La cuenta de administración del sistema (asistencia@lsmb.cl): siempre creada, activa y con todos los permisos."""
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from administracion.permisos import puede_administrar
from administracion.services.admin_sistema import (
    CARGO_ADMIN, RUT_ADMIN, ROL_ADMIN, AdminSistemaError, asegurar_admin_sistema,
)
from alertas.models import Cargo, Cuenta, Funcionario, Permiso, Rol, RolPermiso
from alertas.queries.alcance_queries import tiene_permiso
from alertas.services.configuracion_service import puede_configurar
from inicio.backends import GoogleAccountBackend

EMAIL = "asistencia@lsmb.cl"


def _permisos_del_rol():
    return set(RolPermiso.objects.filter(rol__nombre=ROL_ADMIN).values_list("permiso__codigo", flat=True))


class CreacionTests(TestCase):
    def test_crea_rol_funcionario_y_cuenta(self):
        resultado = asegurar_admin_sistema(EMAIL)
        self.assertIn("funcionario creado", resultado.cambios)
        self.assertIn("cuenta creada", resultado.cambios)
        funcionario = Funcionario.objects.get(email=EMAIL)
        self.assertEqual((funcionario.rut, funcionario.activo, funcionario.cargo.nombre), (RUT_ADMIN, True, CARGO_ADMIN))
        cuenta = funcionario.cuenta
        self.assertEqual((cuenta.rol.nombre, cuenta.activo), (ROL_ADMIN, True))
        self.assertEqual(cuenta.rol.alcance, Rol.ALCANCE_TODOS)

    def test_el_rol_tiene_todos_los_permisos(self):
        asegurar_admin_sistema(EMAIL)
        todos = set(Permiso.objects.values_list("codigo", flat=True))
        self.assertTrue({"revisar_alertas", "configurar_umbrales", "cargar_datos"} <= todos)
        self.assertEqual(_permisos_del_rol(), todos)

    def test_puede_entrar_y_usar_todo(self):
        asegurar_admin_sistema(EMAIL)
        claims = {"email": "Asistencia@LSMB.cl", "email_verified": True, "sub": "sub-admin"}
        usuario = GoogleAccountBackend().authenticate(None, google_claims=claims)
        self.assertIsNotNone(usuario)
        funcionario = usuario.cuenta.funcionario
        self.assertTrue(puede_administrar(funcionario))
        self.assertTrue(puede_configurar(funcionario))
        self.assertTrue(tiene_permiso(funcionario, "revisar_alertas"))

    def test_el_correo_se_compara_sin_distinguir_mayusculas(self):
        asegurar_admin_sistema("Asistencia@LSMB.cl")
        self.assertEqual(Funcionario.objects.get().email, EMAIL)

    def test_sin_correo_falla(self):
        with self.assertRaises(AdminSistemaError):
            asegurar_admin_sistema("  ")


class IdempotenciaYReparacionTests(TestCase):
    def setUp(self):
        asegurar_admin_sistema(EMAIL)
        self.cuenta = Cuenta.objects.get()

    def test_segunda_vez_no_cambia_nada(self):
        cantidades = (Funcionario.objects.count(), Cuenta.objects.count(), Rol.objects.count(), RolPermiso.objects.count())
        self.assertEqual(asegurar_admin_sistema(EMAIL).cambios, [])
        self.assertEqual(
            (Funcionario.objects.count(), Cuenta.objects.count(), Rol.objects.count(), RolPermiso.objects.count()),
            cantidades,
        )

    def test_repara_la_cuenta_desactivada(self):
        Cuenta.objects.update(activo=False)
        self.assertIn("cuenta reactivada", asegurar_admin_sistema(EMAIL).cambios)
        self.assertTrue(Cuenta.objects.get().activo)

    def test_repara_el_funcionario_desactivado(self):
        Funcionario.objects.update(activo=False)
        self.assertIn("funcionario reactivado", asegurar_admin_sistema(EMAIL).cambios)
        self.assertTrue(Funcionario.objects.get().activo)

    def test_repara_el_rol_de_la_cuenta(self):
        otro = Rol.objects.create(nombre="Otro rol")
        Cuenta.objects.update(rol=otro)
        self.assertIn("rol de la cuenta corregido", asegurar_admin_sistema(EMAIL).cambios)
        self.assertEqual(Cuenta.objects.get().rol.nombre, ROL_ADMIN)

    def test_repara_el_usuario_de_la_sesion_inactivo(self):
        usuario = get_user_model().objects.create_user(username="funcionario-admin", password=None)
        usuario.is_active = False
        usuario.save()
        Cuenta.objects.update(usuario=usuario)
        self.assertIn("usuario de la sesión reactivado", asegurar_admin_sistema(EMAIL).cambios)
        usuario.refresh_from_db()
        self.assertTrue(usuario.is_active)

    def test_repone_los_permisos_quitados_y_el_alcance(self):
        RolPermiso.objects.filter(permiso__codigo="cargar_datos").delete()
        Rol.objects.filter(nombre=ROL_ADMIN).update(alcance=Rol.ALCANCE_SELECCIONADOS)
        asegurar_admin_sistema(EMAIL)
        self.assertIn("cargar_datos", _permisos_del_rol())
        self.assertEqual(Rol.objects.get(nombre=ROL_ADMIN).alcance, Rol.ALCANCE_TODOS)

    def test_los_permisos_que_se_creen_despues_se_agregan_solos(self):
        Permiso.objects.create(codigo="permiso_futuro", nombre="Futuro")
        self.assertIn("permiso permiso_futuro agregado al rol", asegurar_admin_sistema(EMAIL).cambios)
        self.assertIn("permiso_futuro", _permisos_del_rol())

    def test_no_toca_el_vinculo_con_google(self):
        Cuenta.objects.update(google_sub="sub-1")
        asegurar_admin_sistema(EMAIL)
        self.assertEqual(Cuenta.objects.get().google_sub, "sub-1")


class DatosExistentesTests(TestCase):
    def test_reutiliza_el_funcionario_que_ya_tiene_ese_correo(self):
        cargo = Cargo.objects.create(nombre="Otro cargo")
        existente = Funcionario.objects.create(cargo=cargo, rut="12345678-5", nombre="Persona", email="Asistencia@lsmb.cl")
        asegurar_admin_sistema(EMAIL)
        existente.refresh_from_db()
        self.assertEqual((Funcionario.objects.count(), existente.nombre, existente.cargo, existente.rut),
                         (1, "Persona", cargo, "12345678-5"))
        self.assertEqual(existente.cuenta.rol.nombre, ROL_ADMIN)

    def test_si_el_rut_reservado_esta_ocupado_falla_sin_dejar_nada_a_medias(self):
        cargo = Cargo.objects.create(nombre="C")
        Funcionario.objects.create(cargo=cargo, rut=RUT_ADMIN, nombre="Otra persona", email="otra@lsmb.cl")
        with self.assertRaisesMessage(AdminSistemaError, RUT_ADMIN):
            asegurar_admin_sistema(EMAIL)
        self.assertFalse(Rol.objects.filter(nombre=ROL_ADMIN).exists())
        self.assertEqual(Funcionario.objects.count(), 1)


class ComandoTests(TestCase):
    def _ejecutar(self):
        salida = StringIO()
        call_command("asegurar_admin_sistema", stdout=salida)
        return salida.getvalue()

    def test_usa_el_correo_de_la_configuracion(self):
        self.assertEqual(settings.ADMIN_SISTEMA_EMAIL, EMAIL)
        self._ejecutar()
        self.assertTrue(Funcionario.objects.filter(email=EMAIL).exists())

    @override_settings(ADMIN_SISTEMA_EMAIL="otra.cuenta@lsmb.cl")
    def test_el_correo_se_puede_cambiar_por_configuracion(self):
        self._ejecutar()
        self.assertEqual(Funcionario.objects.get().email, "otra.cuenta@lsmb.cl")

    def test_informa_lo_que_hizo_y_luego_que_ya_estaba_lista(self):
        self.assertIn("cuenta creada", self._ejecutar())
        self.assertIn("ya estaba lista", self._ejecutar())

    def test_error_de_datos_se_informa_como_error_de_comando(self):
        cargo = Cargo.objects.create(nombre="C")
        Funcionario.objects.create(cargo=cargo, rut=RUT_ADMIN, nombre="Otra persona", email="otra@lsmb.cl")
        with self.assertRaises(CommandError):
            self._ejecutar()


class ArranqueTests(TestCase):
    def test_el_entrypoint_la_asegura_al_iniciar(self):
        """Si alguien saca la llamada del entrypoint, la cuenta deja de repararse en cada arranque."""
        texto = (Path(settings.BASE_DIR) / "entrypoint.sh").read_text(encoding="utf-8")
        self.assertIn("manage.py asegurar_admin_sistema", texto)
        self.assertLess(texto.index("sembrar_estados"), texto.index("asegurar_admin_sistema"))
        self.assertLess(texto.index("asegurar_admin_sistema"), texto.index("exec "))
