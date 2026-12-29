"""Nota de Configuración de alertas: roles que reciben todas las alertas aunque no salgan en «Notificar a»."""
from django.test import TestCase
from django.urls import reverse

from alertas.models import Permiso, Rol, RolPermiso
from inicio.test_utils import crear_funcionario_autenticado

TEXTO = "siempre todas las alertas"


class NotaRolesQueRecibenTodoTests(TestCase):
    def setUp(self):
        crear_funcionario_autenticado(self.client, permisos=("configurar_umbrales",))
        self.revisar = Permiso.objects.get_or_create(codigo="revisar_alertas", defaults={"nombre": "Revisar"})[0]
        Rol.objects.update(recibe_todos_los_cursos_marcados=False)

    def rol(self, nombre, con_permiso=True, recibe=True):
        rol = Rol.objects.create(nombre=nombre, recibe_todos_los_cursos_marcados=recibe)
        if con_permiso:
            RolPermiso.objects.create(rol=rol, permiso=self.revisar)

    def pagina(self):
        return self.client.get(reverse("alertas_configuracion"))

    def test_sin_roles_asi_no_hay_nota(self):
        self.rol("Rol comun", recibe=False)
        self.rol("Sin permiso de alertas", con_permiso=False)  # no es destinatario: no recibe nada
        self.assertNotContains(self.pagina(), TEXTO)

    def test_nombra_a_los_roles_en_singular_y_en_plural(self):
        self.rol("Zeta")
        self.assertContains(self.pagina(), f"Zeta recibe {TEXTO}")
        self.rol("Alfa")
        self.assertContains(self.pagina(), f"Alfa, Zeta reciben {TEXTO}")
