"""Administración exige el permiso `cargar_datos` (y Accesos, además, `gestionar_accesos`): una prueba por ruta, más
una que impide olvidar rutas nuevas."""
import importlib
import uuid

from django.apps import apps
from django.test import TestCase
from django.urls import reverse

from administracion import urls as urls_administracion
from administracion.services.admin_sistema import ROL_ADMIN, asegurar_admin_sistema
from alertas.models import Permiso, Rol, RolPermiso
from inicio.test_utils import crear_funcionario_autenticado

# nombre de la ruta -> argumentos con los que se invierte
RUTAS = {
    "administracion": {},
    "preparar_ambiente_prueba": {},
    "limpiar_datos_cargas": {},
    "estado_carga_datos": {"carga_id": uuid.uuid4()},
    "resultado_carga_datos": {"carga_id": uuid.uuid4()},
    "descargar_plantilla_carga": {"tipo": "matriculas"},
    "eliminar_alumnos": {},
    "matricular_alumno": {},
    "editar_matricula": {"matricula_id": 1},
    "crear_curso_admin": {},
    "editar_curso_admin": {"curso_id": 1},
    "eliminar_curso": {"curso_id": 1},
    "crear_funcionario": {},
    "editar_funcionario": {"funcionario_id": 1},
    "crear_cargo": {},
    "revisar_personal": {},
    "confirmar_personal": {},
    "simulador_correos": {},
    "simulador_correos_enviar_todos": {},
    "simulador_correo_vista_previa": {"funcionario_id": 1},
    "simulador_correo_enviar": {"funcionario_id": 1},
    "crear_periodo": {},
    "editar_periodo": {"periodo_id": 1},
}

# Rutas de Accesos (roles y cuentas): piden `gestionar_accesos` y no `cargar_datos`.
RUTAS_ACCESOS = {
    "accesos": {},
    "crear_rol": {},
    "editar_rol": {"rol_id": 1},
    "eliminar_rol": {"rol_id": 1},
    "cuentas": {},
    "crear_cuenta": {"funcionario_id": 1},
    "cambiar_rol_cuenta": {"cuenta_id": 1},
    "activar_cuenta": {"cuenta_id": 1},
    "desactivar_cuenta": {"cuenta_id": 1},
}


def _urls(rutas=None):
    rutas = {**RUTAS, **RUTAS_ACCESOS} if rutas is None else rutas
    return [(nombre, reverse(nombre, kwargs=kwargs)) for nombre, kwargs in rutas.items()]


class RutasCubiertasTests(TestCase):
    def test_toda_ruta_de_administracion_esta_en_la_lista(self):
        """Si se agrega una ruta a administracion/urls.py hay que agregarla aquí (y decorar su vista)."""
        nombres = {patron.name for patron in urls_administracion.urlpatterns}
        self.assertEqual(nombres, set(RUTAS) | set(RUTAS_ACCESOS))

    def test_ninguna_ruta_esta_en_las_dos_listas(self):
        self.assertFalse(set(RUTAS) & set(RUTAS_ACCESOS))


class SinPermisoTests(TestCase):
    def test_sin_cargar_datos_toda_ruta_responde_403(self):
        crear_funcionario_autenticado(self.client)
        for nombre, url in _urls():
            for metodo in ("get", "post"):
                with self.subTest(ruta=nombre, metodo=metodo):
                    respuesta = getattr(self.client, metodo)(url)
                    self.assertEqual(respuesta.status_code, 403)

    def test_otro_permiso_no_alcanza(self):
        crear_funcionario_autenticado(self.client, permisos=("configurar_umbrales", "revisar_alertas"))
        self.assertEqual(self.client.get(reverse("administracion")).status_code, 403)

    def test_consulta_ajax_recibe_json(self):
        crear_funcionario_autenticado(self.client)
        url = reverse("estado_carga_datos", kwargs={"carga_id": uuid.uuid4()})
        respuesta = self.client.get(url, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(respuesta.status_code, 403)
        self.assertEqual(respuesta.json(), {"ok": False, "error": "sin_permiso"})

    def test_pagina_sin_permiso_es_texto_plano(self):
        crear_funcionario_autenticado(self.client)
        respuesta = self.client.get(reverse("administracion"))
        self.assertEqual(respuesta["Content-Type"], "text/plain; charset=utf-8")
        self.assertContains(respuesta, "No tienes permiso", status_code=403)

    def test_navbar_oculta_administracion_sin_cargar_datos(self):
        crear_funcionario_autenticado(self.client)
        respuesta = self.client.get(reverse("monitoreo"))
        self.assertNotContains(respuesta, f'href="{reverse("administracion")}"')

    def test_sin_sesion_redirige_al_login(self):
        respuesta = self.client.get(reverse("administracion"))
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(respuesta["Location"].split("?")[0], reverse("login"))


class ConPermisoTests(TestCase):
    def setUp(self):
        crear_funcionario_autenticado(self.client, permisos=("cargar_datos",))

    def test_la_pagina_abre(self):
        self.assertEqual(self.client.get(reverse("administracion")).status_code, 200)

    def test_ninguna_ruta_responde_403(self):
        for nombre, url in _urls(RUTAS):
            with self.subTest(ruta=nombre):
                self.assertNotEqual(self.client.get(url).status_code, 403)

    def test_navbar_muestra_administracion_con_cargar_datos(self):
        respuesta = self.client.get(reverse("monitoreo"))
        self.assertContains(respuesta, f'href="{reverse("administracion")}"')


class PermisoRealTests(TestCase):
    def test_la_migracion_crea_el_permiso_real(self):
        permiso = Permiso.objects.get(codigo="cargar_datos")
        self.assertEqual(permiso.nombre, "Cargar datos")
        self.assertNotIn("ficticio", permiso.descripcion)


class PermisoGestionarAccesosTests(TestCase):
    """Roles y cuentas piden `gestionar_accesos`, que es otro permiso: cargar datos no alcanza ni hace falta."""

    def test_cargar_datos_no_alcanza_para_accesos(self):
        crear_funcionario_autenticado(self.client, permisos=("cargar_datos",))
        for nombre, url in _urls(RUTAS_ACCESOS):
            for metodo in ("get", "post"):
                with self.subTest(ruta=nombre, metodo=metodo):
                    respuesta = getattr(self.client, metodo)(url)
                    self.assertEqual(respuesta.status_code, 403)
                    self.assertContains(respuesta, "No tienes permiso para gestionar accesos", status_code=403)

    def test_gestionar_accesos_no_abre_el_resto_de_administracion(self):
        crear_funcionario_autenticado(self.client, permisos=("gestionar_accesos",))
        for nombre, url in _urls(RUTAS):
            with self.subTest(ruta=nombre):
                self.assertEqual(self.client.get(url).status_code, 403)
        for nombre, url in _urls(RUTAS_ACCESOS):
            with self.subTest(ruta=nombre):
                self.assertNotEqual(self.client.get(url).status_code, 403)

    def test_con_los_dos_permisos_ninguna_ruta_responde_403(self):
        crear_funcionario_autenticado(self.client, permisos=("cargar_datos", "gestionar_accesos"))
        for nombre, url in _urls():
            with self.subTest(ruta=nombre):
                self.assertNotEqual(self.client.get(url).status_code, 403)

    def test_otro_permiso_no_alcanza(self):
        crear_funcionario_autenticado(self.client, permisos=("revisar_alertas", "ver_como_otro_rol"))
        self.assertEqual(self.client.get(reverse("accesos")).status_code, 403)

    def test_sin_sesion_redirige_al_login(self):
        respuesta = self.client.get(reverse("accesos"))
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(respuesta["Location"].split("?")[0], reverse("login"))

    def test_el_enlace_de_administracion_solo_aparece_con_el_permiso(self):
        crear_funcionario_autenticado(self.client, permisos=("cargar_datos",))
        self.assertNotContains(self.client.get(reverse("administracion")), reverse("accesos"))
        RolPermiso.objects.all().delete()
        for codigo in ("cargar_datos", "gestionar_accesos"):
            RolPermiso.objects.create(
                rol=Rol.objects.get(nombre="Rol de sesión de prueba"), permiso=Permiso.objects.get(codigo=codigo),
            )
        self.assertContains(self.client.get(reverse("administracion")), reverse("accesos"))


class PermisoGestionarAccesosRealTests(TestCase):
    def test_la_migracion_crea_el_permiso_real(self):
        permiso = Permiso.objects.get(codigo="gestionar_accesos")
        self.assertEqual(permiso.nombre, "Gestionar accesos")
        self.assertIn("roles", permiso.descripcion)

    def test_ninguna_migracion_lo_asigna_a_un_rol(self):
        self.assertFalse(RolPermiso.objects.filter(permiso__codigo="gestionar_accesos").exists())

    def test_correr_la_migracion_otra_vez_no_duplica_ni_pisa(self):
        Permiso.objects.filter(codigo="gestionar_accesos").update(nombre="Otro")
        migracion = importlib.import_module("alertas.migrations.0022_permiso_gestionar_accesos")
        migracion.crear_permiso(apps, None)
        migracion.crear_permiso(apps, None)
        self.assertEqual(Permiso.objects.filter(codigo="gestionar_accesos").count(), 1)
        self.assertEqual(Permiso.objects.get(codigo="gestionar_accesos").nombre, "Gestionar accesos")

    def test_la_cuenta_de_administracion_del_sistema_lo_recibe_al_arrancar(self):
        asegurar_admin_sistema("administracion@example.org")
        rol = Rol.objects.get(nombre=ROL_ADMIN)
        self.assertTrue(RolPermiso.objects.filter(rol=rol, permiso__codigo="gestionar_accesos").exists())
