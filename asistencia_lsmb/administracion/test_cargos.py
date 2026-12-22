"""Cargo: rol por defecto y marca "puede ser profesor jefe" (desplegable del curso, formulario de cargo y migración)."""
import importlib

from django.apps import apps
from django.test import TestCase
from django.urls import reverse

from academico.models import Curso, PeriodoAcademico
from administracion.forms import CargoForm, CursoForm
from alertas.models import Cargo, Funcionario, Rol
from inicio.test_utils import crear_funcionario_autenticado

migracion_0019 = importlib.import_module("alertas.migrations.0019_cargo_valores_iniciales")


def _funcionario(cargo, numero, activo=True, nombre=None):
    return Funcionario.objects.create(
        cargo=cargo, rut=f"7000{numero:04d}-0", nombre=nombre or f"Funcionario {numero}",
        email=f"funcionario{numero}@lsmb.cl", activo=activo,
    )


def _opciones(**kwargs):
    return set(CursoForm(**kwargs).fields["profesor_jefe"].queryset)


class CargoModeloTests(TestCase):
    def test_un_cargo_nuevo_no_tiene_rol_ni_puede_ser_profesor_jefe(self):
        cargo = Cargo.objects.create(nombre="Secretaría")
        self.assertIsNone(cargo.rol_por_defecto)
        self.assertFalse(cargo.puede_ser_profesor_jefe)

    def test_borrar_el_rol_deja_el_cargo_sin_rol_por_defecto(self):
        rol = Rol.objects.create(nombre="Rol temporal")
        cargo = Cargo.objects.create(nombre="Secretaría", rol_por_defecto=rol)
        rol.delete()
        cargo.refresh_from_db()
        self.assertIsNone(cargo.rol_por_defecto)


class DesplegableProfesorJefeTests(TestCase):
    def setUp(self):
        self.docente = Cargo.objects.create(nombre="Docente de aula", puede_ser_profesor_jefe=True)
        self.inspector = Cargo.objects.create(nombre="Inspector")

    def test_ofrece_solo_funcionarios_activos_con_un_cargo_marcado(self):
        activo = _funcionario(self.docente, 1)
        _funcionario(self.docente, 2, activo=False)
        _funcionario(self.inspector, 3)
        self.assertEqual(_opciones(), {activo})

    def test_no_depende_del_nombre_del_cargo(self):
        profesor_sin_marca = Cargo.objects.create(nombre="Profesor")
        _funcionario(profesor_sin_marca, 1)
        con_marca = _funcionario(self.docente, 2)
        self.assertEqual(_opciones(), {con_marca})

    def test_sin_cargos_marcados_la_lista_queda_vacia(self):
        Cargo.objects.update(puede_ser_profesor_jefe=False)
        _funcionario(self.docente, 1)
        _funcionario(self.inspector, 2)
        self.assertEqual(_opciones(), set())

    def test_al_editar_se_conserva_el_jefe_actual_aunque_ya_no_califique(self):
        periodo = PeriodoAcademico.objects.create(anio=2026, fecha_inicio="2026-03-01", fecha_fin="2026-12-31")
        jefe = _funcionario(self.docente, 1)
        curso = Curso.objects.create(periodo=periodo, nivel=1, grupo="A", profesor_jefe=jefe)
        self.docente.puede_ser_profesor_jefe = False
        self.docente.save()
        jefe.activo = False
        jefe.save()
        self.assertEqual(_opciones(instance=curso), {jefe})
        self.assertEqual(_opciones(), set())  # un curso nuevo no lo ofrece
        form = CursoForm(
            data={"periodo": periodo.pk, "nivel": "1", "grupo": "A", "profesor_jefe": jefe.pk}, instance=curso,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().profesor_jefe, jefe)

    def test_otro_funcionario_que_no_califica_se_rechaza(self):
        periodo = PeriodoAcademico.objects.create(anio=2026, fecha_inicio="2026-03-01", fecha_fin="2026-12-31")
        no_califica = _funcionario(self.inspector, 1)
        form = CursoForm(data={"periodo": periodo.pk, "nivel": "1", "grupo": "A", "profesor_jefe": no_califica.pk})
        self.assertFalse(form.is_valid())
        self.assertIn("profesor_jefe", form.errors)


class PantallasTests(TestCase):
    def setUp(self):
        crear_funcionario_autenticado(self.client, permisos=("cargar_datos",))

    def test_el_formulario_de_curso_avisa_si_no_hay_funcionarios_disponibles(self):
        respuesta = self.client.get(reverse("crear_curso_admin"))
        self.assertContains(respuesta, "No hay funcionarios disponibles")

    def test_el_formulario_de_curso_no_avisa_si_hay_funcionarios_disponibles(self):
        _funcionario(Cargo.objects.create(nombre="Docente", puede_ser_profesor_jefe=True), 1, nombre="Ana Docente")
        respuesta = self.client.get(reverse("crear_curso_admin"))
        self.assertNotContains(respuesta, "No hay funcionarios disponibles")
        self.assertContains(respuesta, "Ana Docente")

    def test_crear_cargo_guarda_el_rol_por_defecto_y_la_marca(self):
        rol = Rol.objects.create(nombre="Profesor")
        respuesta = self.client.post(reverse("crear_cargo"), {
            "nombre": "Docente de aula", "rol_por_defecto": rol.pk, "puede_ser_profesor_jefe": "on",
        })
        self.assertEqual(respuesta.status_code, 302)
        cargo = Cargo.objects.get(nombre="Docente de aula")
        self.assertEqual((cargo.rol_por_defecto, cargo.puede_ser_profesor_jefe), (rol, True))

    def test_crear_cargo_con_solo_el_nombre(self):
        self.client.post(reverse("crear_cargo"), {"nombre": "Secretaría"})
        cargo = Cargo.objects.get(nombre="Secretaría")
        self.assertEqual((cargo.rol_por_defecto, cargo.puede_ser_profesor_jefe), (None, False))

    def test_el_formulario_de_cargo_lista_los_roles_ordenados(self):
        Rol.objects.create(nombre="Zeta")
        Rol.objects.create(nombre="Alfa")
        nombres = [str(rol) for rol in CargoForm().fields["rol_por_defecto"].queryset]
        self.assertEqual(nombres, sorted(nombres))

    def test_la_tabla_de_cargos_muestra_rol_y_marca(self):
        rol = Rol.objects.create(nombre="Rol visible")
        Cargo.objects.create(nombre="Cargo con rol", rol_por_defecto=rol, puede_ser_profesor_jefe=True)
        respuesta = self.client.get(reverse("administracion"))
        self.assertContains(respuesta, "Rol visible")
        self.assertContains(respuesta, "Puede ser profesor jefe")


class MigracionValoresInicialesTests(TestCase):
    """0019 completa los cargos que ya existen en el servidor (los creó `crear_accesos` antes de estos campos)."""

    def completar(self):
        migracion_0019.completar_cargos(apps, None)

    def cargo(self, nombre):
        return Cargo.objects.get(nombre=nombre)

    def test_marca_el_cargo_profesor_sin_importar_las_mayusculas(self):
        Cargo.objects.create(nombre="profesor")
        Cargo.objects.create(nombre="Inspector")
        Cargo.objects.create(nombre="Docente de aula")
        self.completar()
        marcados = set(Cargo.objects.filter(puede_ser_profesor_jefe=True).values_list("nombre", flat=True))
        self.assertEqual(marcados, {"profesor"})

    def test_asigna_el_rol_por_defecto_segun_lo_que_hizo_crear_accesos(self):
        roles = {n: Rol.objects.create(nombre=n) for n in ("Profesor", "Rector", "Administrador", "Funcionario")}
        for nombre in ("Profesor", "Director", "Informático", "Sin función", "Auxiliar"):
            Cargo.objects.create(nombre=nombre)
        self.completar()
        self.assertEqual(self.cargo("Profesor").rol_por_defecto, roles["Profesor"])
        self.assertEqual(self.cargo("Director").rol_por_defecto, roles["Rector"])
        self.assertEqual(self.cargo("Informático").rol_por_defecto, roles["Administrador"])
        self.assertEqual(self.cargo("Sin función").rol_por_defecto, roles["Funcionario"])
        self.assertIsNone(self.cargo("Auxiliar").rol_por_defecto)  # cargo que no conoce

    def test_si_el_rol_no_existe_el_cargo_queda_sin_rol_por_defecto(self):
        Cargo.objects.create(nombre="Director")
        self.completar()
        self.assertIsNone(self.cargo("Director").rol_por_defecto)

    def test_no_pisa_un_rol_por_defecto_ya_elegido(self):
        Rol.objects.create(nombre="Rector")
        elegido = Rol.objects.create(nombre="Elegido")
        Cargo.objects.create(nombre="Director", rol_por_defecto=elegido)
        self.completar()
        self.assertEqual(self.cargo("Director").rol_por_defecto, elegido)

    def test_es_idempotente(self):
        Rol.objects.create(nombre="Profesor")
        Cargo.objects.create(nombre="Profesor")
        self.completar()
        antes = list(Cargo.objects.values_list("pk", "rol_por_defecto_id", "puede_ser_profesor_jefe"))
        self.completar()
        self.assertEqual(list(Cargo.objects.values_list("pk", "rol_por_defecto_id", "puede_ser_profesor_jefe")), antes)
