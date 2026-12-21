"""Migracion 0012: "Asistente social" pasa a llamarse "Trabajadora social".

Se prueban las funciones de la migracion con los modelos actuales (renombrar no depende del esquema).
"""
import importlib

from django.apps import apps
from django.test import TestCase

from alertas.models import Cargo, Cuenta, Funcionario, Rol

migracion = importlib.import_module("alertas.migrations.0012_trabajadora_social")


class MigracionTrabajadoraSocialTests(TestCase):
    def _funcionario(self, numero, nombre, correo, rol, cargo):
        funcionario = Funcionario.objects.create(
            cargo=cargo, rut=f"9900000{numero}-0", nombre=nombre, email=correo,
        )
        Cuenta.objects.create(funcionario=funcionario, rol=rol)
        return funcionario

    def _antes(self):
        self.rol = Rol.objects.create(nombre="Asistente social", recibe_todos_los_cursos_marcados=True)
        self.cargo = Cargo.objects.create(nombre="Asistente social")
        self.uno = self._funcionario(
            1, "Asistente social Prueba 1", "asistencia+asistentesocial1@lsmb.cl", self.rol, self.cargo,
        )
        self.dos = self._funcionario(
            2, "Asistente social Prueba 2", "Yo+AsistenteSocial2@Gmail.com", self.rol, self.cargo,
        )

    def _adelante(self):
        migracion.a_trabajadora_social(apps, None)

    def _recargar(self, *objetos):
        for objeto in objetos:
            objeto.refresh_from_db()

    def test_renombra_rol_cargo_y_funcionarios_de_prueba(self):
        self._antes()
        self._adelante()
        self._recargar(self.rol, self.cargo, self.uno, self.dos)
        self.assertEqual(self.rol.nombre, "Trabajadora social")
        self.assertTrue(self.rol.recibe_todos_los_cursos_marcados)
        self.assertEqual(self.cargo.nombre, "Trabajadora social")
        self.assertEqual(self.uno.nombre, "Trabajadora social Prueba 1")
        self.assertEqual(self.uno.email, "asistencia+trabajadorasocial1@lsmb.cl")
        self.assertEqual(self.dos.nombre, "Trabajadora social Prueba 2")
        self.assertEqual(self.dos.email, "Yo+trabajadorasocial2@Gmail.com")
        self.assertEqual(self.uno.cuenta.rol, self.rol)

    def test_el_nombre_del_rol_se_reconoce_sin_distinguir_mayusculas(self):
        rol = Rol.objects.create(nombre="ASISTENTE SOCIAL")
        self._adelante()
        rol.refresh_from_db()
        self.assertEqual(rol.nombre, "Trabajadora social")

    def test_es_idempotente(self):
        self._antes()
        self._adelante()
        self._adelante()
        self.assertEqual(Rol.objects.get().nombre, "Trabajadora social")
        self.assertEqual(Cargo.objects.get().nombre, "Trabajadora social")
        self.assertEqual(
            sorted(Funcionario.objects.values_list("email", flat=True)),
            ["Yo+trabajadorasocial2@Gmail.com", "asistencia+trabajadorasocial1@lsmb.cl"],
        )

    def test_no_toca_otros_roles_ni_funcionarios(self):
        self._antes()
        otro_rol = Rol.objects.create(nombre="Rector")
        otro_cargo = Cargo.objects.create(nombre="Rector")
        otro = self._funcionario(3, "Rector Prueba 1", "asistencia+rector1@lsmb.cl", otro_rol, otro_cargo)
        real = self._funcionario(4, "Maria Perez", "maria.perez@liceo.cl", self.rol, self.cargo)
        parecido = self._funcionario(5, "Asistente social Prueba 3", "asistente.social@liceo.cl", self.rol, self.cargo)
        self._adelante()
        self._recargar(otro_rol, otro_cargo, otro, real, parecido)
        self.assertEqual((otro_rol.nombre, otro_cargo.nombre), ("Rector", "Rector"))
        self.assertEqual((otro.nombre, otro.email), ("Rector Prueba 1", "asistencia+rector1@lsmb.cl"))
        self.assertEqual((real.nombre, real.email), ("Maria Perez", "maria.perez@liceo.cl"))
        # Sigue el patron del nombre pero su correo no es de prueba: solo cambia el nombre.
        self.assertEqual((parecido.nombre, parecido.email), ("Trabajadora social Prueba 3", "asistente.social@liceo.cl"))

    def test_si_ya_existe_el_nombre_nuevo_no_se_renombra_ni_se_mezcla(self):
        antiguo = Rol.objects.create(nombre="Asistente social")
        nuevo = Rol.objects.create(nombre="Trabajadora social")
        cargo_antiguo = Cargo.objects.create(nombre="Asistente social")
        Cargo.objects.create(nombre="Trabajadora social")
        self._adelante()
        self._recargar(antiguo, nuevo, cargo_antiguo)
        self.assertEqual(antiguo.nombre, "Asistente social")
        self.assertEqual(cargo_antiguo.nombre, "Asistente social")
        self.assertEqual(Rol.objects.count(), 2)
        self.assertEqual(Cargo.objects.count(), 2)

    def test_no_pisa_el_correo_de_otro_funcionario(self):
        self._antes()
        self._funcionario(6, "Otra persona", "asistencia+trabajadorasocial1@lsmb.cl", self.rol, self.cargo)
        self._adelante()
        self.uno.refresh_from_db()
        self.assertEqual(self.uno.nombre, "Trabajadora social Prueba 1")
        self.assertEqual(self.uno.email, "asistencia+asistentesocial1@lsmb.cl")

    def test_sin_datos_no_hace_nada(self):
        self._adelante()
        self.assertEqual((Rol.objects.count(), Cargo.objects.count(), Funcionario.objects.count()), (0, 0, 0))

    def test_se_puede_revertir(self):
        self._antes()
        self._adelante()
        migracion.a_asistente_social(apps, None)
        self._recargar(self.rol, self.cargo, self.uno, self.dos)
        self.assertEqual((self.rol.nombre, self.cargo.nombre), ("Asistente social", "Asistente social"))
        self.assertEqual(self.uno.nombre, "Asistente social Prueba 1")
        self.assertEqual(self.uno.email, "asistencia+asistentesocial1@lsmb.cl")
        self.assertEqual(self.dos.email, "Yo+asistentesocial2@Gmail.com")
