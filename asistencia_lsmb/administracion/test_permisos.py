"""Administración exige el permiso `cargar_datos`: una prueba por ruta, más una que impide olvidar rutas nuevas."""
import uuid

from django.test import TestCase
from django.urls import reverse

from administracion import urls as urls_administracion
from alertas.models import Permiso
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
    "crear_funcionario": {},
    "editar_funcionario": {"funcionario_id": 1},
    "crear_cargo": {},
    "crear_periodo": {},
    "editar_periodo": {"periodo_id": 1},
}


def _urls():
    return [(nombre, reverse(nombre, kwargs=kwargs)) for nombre, kwargs in RUTAS.items()]


class RutasCubiertasTests(TestCase):
    def test_toda_ruta_de_administracion_esta_en_la_lista(self):
        """Si se agrega una ruta a administracion/urls.py hay que agregarla aquí (y decorar su vista)."""
        nombres = {patron.name for patron in urls_administracion.urlpatterns}
        self.assertEqual(nombres, set(RUTAS))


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
        for nombre, url in _urls():
            with self.subTest(ruta=nombre):
                self.assertNotEqual(self.client.get(url).status_code, 403)


class PermisoRealTests(TestCase):
    def test_la_migracion_crea_el_permiso_real(self):
        permiso = Permiso.objects.get(codigo="cargar_datos")
        self.assertEqual(permiso.nombre, "Cargar datos")
        self.assertNotIn("ficticio", permiso.descripcion)
