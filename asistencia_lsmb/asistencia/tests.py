import datetime

from django.urls import reverse
from django.test import TestCase

from academico.models import Alumno, Curso, EstadoMatricula, Matricula, PeriodoAcademico
from alertas.models import Cargo, Estado, Funcionario
from asistencia.models import (
	Asistencia_Alumnos,
	Estados_Solicitud,
	Justificaciones,
	Paso_Lista,
	Tipos_Asistencia,
)
from inicio.test_utils import crear_funcionario_autenticado


class ModificarAsistenciaTests(TestCase):
	def setUp(self):
		self.sesion = crear_funcionario_autenticado(self.client)
		periodo = PeriodoAcademico.objects.create(
			anio=2026,
			fecha_inicio=datetime.date(2026, 3, 1),
			fecha_fin=datetime.date(2026, 12, 31),
		)
		curso = Curso.objects.create(periodo=periodo, nivel=1, grupo="A")
		estado_matricula = EstadoMatricula.objects.get_or_create(nombre="vigente")[0]
		alumno = Alumno.objects.create(nombre="Estudiante de Prueba", rut="11111111-1")
		Matricula.objects.create(
			alumno=alumno,
			curso=curso,
			periodo=periodo,
			estado_matricula=estado_matricula,
			fecha_matricula=periodo.fecha_inicio,
		)
		cargo = Cargo.objects.create(nombre="Inspector")
		funcionario = Funcionario.objects.create(
			cargo=cargo,
			rut="22222222-2",
			nombre="Inspector de Prueba",
			email="inspector@example.com",
		)
		Estado.objects.create(nombre="Crítico", umbral_minimo=0, es_no_ideal=True)
		# Los tipos pueden venir sembrados por migración: se reutilizan sin distinguir mayúsculas.
		presente = Tipos_Asistencia.objects.get_or_create(
			nombre__iexact="presente", defaults={"nombre": "Presente", "cuenta_como_ausencia": False},
		)[0]
		ausente = Tipos_Asistencia.objects.get_or_create(
			nombre__iexact="ausente", defaults={"nombre": "Ausente", "cuenta_como_ausencia": True},
		)[0]

		self.curso = curso
		self.alumno = alumno
		self.funcionario = funcionario
		self.presente = presente
		self.ausente = ausente
		self.fecha = datetime.date(2026, 10, 4)

	def _datos(self, presentes):
		datos = {
			"curso": self.curso.pk,
			"fecha": self.fecha.isoformat(),
		}
		if presentes:
			datos["presentes"] = [str(self.alumno.pk)]
		return datos

	def test_post_actualiza_la_asistencia_existente(self):
		url = reverse("registrar_asistencia")

		primera_respuesta = self.client.post(url, self._datos(presentes=True))

		self.assertEqual(primera_respuesta.status_code, 302)
		self.assertEqual(Paso_Lista.objects.count(), 1)
		self.assertEqual(Asistencia_Alumnos.objects.get().tipo_asistencia, self.presente)

		segunda_respuesta = self.client.post(url, self._datos(presentes=False))

		self.assertEqual(segunda_respuesta.status_code, 302)
		self.assertEqual(Paso_Lista.objects.count(), 1)
		self.assertEqual(Asistencia_Alumnos.objects.count(), 1)
		self.assertEqual(Asistencia_Alumnos.objects.get().tipo_asistencia, self.ausente)

	def test_el_paso_de_lista_queda_a_nombre_de_quien_tiene_la_sesion(self):
		self.client.post(reverse("registrar_asistencia"), self._datos(presentes=True))

		self.assertEqual(Paso_Lista.objects.get().funcionario, self.sesion)

	def test_ignora_un_funcionario_enviado_por_post(self):
		datos = {**self._datos(presentes=True), "funcionario": self.funcionario.pk}

		self.client.post(reverse("registrar_asistencia"), datos)

		self.assertEqual(Paso_Lista.objects.get().funcionario, self.sesion)

	def test_el_formulario_no_pide_funcionario_y_dice_quien_registra(self):
		url = f"{reverse('registrar_asistencia')}?curso={self.curso.pk}&fecha={self.fecha.isoformat()}"

		respuesta = self.client.get(url)

		self.assertNotContains(respuesta, 'name="funcionario"')
		self.assertContains(respuesta, "Registrando como")
		self.assertContains(respuesta, self.sesion.nombre)

	def test_ausencia_futura_usa_justificacion_aprobada(self):
		estado_aprobada = Estados_Solicitud.objects.create(
			nombre="Aprobada",
			es_estado_final=True,
			cubre_ausencia=True,
		)
		justificacion = Justificaciones.objects.create(
			alumno=self.alumno,
			estado_solicitud=estado_aprobada,
			fecha_inicio=self.fecha,
			fecha_fin=self.fecha,
			resumen="Viaje deportivo",
		)

		respuesta = self.client.post(
			reverse("registrar_asistencia"),
			self._datos(presentes=False),
		)

		self.assertEqual(respuesta.status_code, 302)
		asistencia = Asistencia_Alumnos.objects.get()
		self.assertEqual(asistencia.tipo_asistencia, self.ausente)
		self.assertEqual(asistencia.justificacion, justificacion)
