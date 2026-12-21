"""Adaptador de alertas a los diccionarios que consumen las tarjetas del listado y la campana."""
import datetime
import itertools
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from academico.models import Alumno, Curso, EstadoMatricula, Matricula, PeriodoAcademico
from alertas.models import Alerta, Estado, EstadoAlumno, HistorialEstadoAlumno
from alertas.queries.alerta_queries import alertas_vigentes, con_estado_anterior
from alertas.services.colores_nivel import clases_tarjeta
from alertas.services.tarjetas_alerta import tarjetas_alerta

UN_DIA = datetime.timedelta(days=1)


class TarjetasBase(TestCase):
    def setUp(self):
        self.hoy = timezone.localdate()
        self.periodo = PeriodoAcademico.objects.create(
            anio=self.hoy.year, fecha_inicio=self.hoy - 60 * UN_DIA, fecha_fin=self.hoy + 60 * UN_DIA,
        )
        self.c4b = Curso.objects.create(periodo=self.periodo, nivel=4, grupo="B")
        self.c1a = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="A")
        self.grave = Estado.objects.create(nombre="Grave", umbral_minimo=0, es_no_ideal=True, color="rojo")
        self.leve = Estado.objects.create(nombre="Leve", umbral_minimo=75, es_no_ideal=True, color="amarillo")
        self.bien = Estado.objects.create(nombre="Bien", umbral_minimo=90, es_no_ideal=False, color="verde")
        self._ruts = itertools.count(1)

    def _caso(self, curso, estado, porcentaje=60, nombre="Ana Pérez", anterior=None, con_historial=True):
        alumno = Alumno.objects.create(nombre=nombre, rut=f"{next(self._ruts):08d}-1")
        Matricula.objects.create(
            alumno=alumno, curso=curso, periodo=self.periodo,
            estado_matricula=EstadoMatricula.objects.get_or_create(nombre="vigente")[0],
            fecha_matricula=self.hoy - 30 * UN_DIA,
        )
        if porcentaje is not None:
            EstadoAlumno.objects.create(
                alumno=alumno, periodo=self.periodo, estado=estado, porcentaje_asistencia=porcentaje,
            )
        if con_historial:
            HistorialEstadoAlumno.objects.create(
                alumno=alumno, periodo=self.periodo, estado_nuevo=estado, estado_anterior=anterior,
            )
        return Alerta.objects.create(alumno=alumno, periodo=self.periodo, estado=estado)

    def _tarjetas(self):
        return tarjetas_alerta(con_estado_anterior(alertas_vigentes(self.periodo)))

    def _una(self):
        [tarjeta] = self._tarjetas()
        return tarjeta


class ContratoTests(TarjetasBase):
    def test_entrega_los_datos_que_consumen_las_plantillas(self):
        alerta = self._caso(self.c4b, self.grave, porcentaje=Decimal("72.00"), anterior=self.leve)
        tarjeta = self._una()
        self.assertEqual(tarjeta["id"], alerta.pk)
        self.assertEqual(tarjeta["alumno"], {"id": alerta.alumno_id, "nombre": "Ana Pérez", "rut": alerta.alumno.rut})
        self.assertEqual(tarjeta["curso"], {"nivel_romano": "IV", "grupo": "B"})
        self.assertEqual(tarjeta["nivel"], {
            "id": self.grave.pk, "nombre": "Grave", "color": "rojo", "clases": clases_tarjeta("rojo"),
        })
        self.assertEqual(tarjeta["nivel_anterior"], "Leve")
        self.assertEqual(tarjeta["porcentaje"], "72%")
        self.assertFalse(tarjeta["revisada"])
        self.assertEqual(tarjeta["fecha_creacion"], alerta.fecha_creacion)

    def test_el_color_del_estado_pasa_tal_cual_incluido_el_gris(self):
        self._caso(self.c1a, Estado.objects.create(nombre="Neutro", umbral_minimo=50, es_no_ideal=True))
        self.assertEqual(self._una()["nivel"]["color"], "gris")

    def test_sin_historial_no_hay_nivel_anterior(self):
        self._caso(self.c1a, self.grave, con_historial=False)
        self.assertIsNone(self._una()["nivel_anterior"])

    def test_un_historial_sin_estado_anterior_no_tiene_nivel_anterior(self):
        self._caso(self.c1a, self.grave, anterior=None)
        self.assertIsNone(self._una()["nivel_anterior"])

    def test_la_alerta_revisada_se_marca(self):
        alerta = self._caso(self.c1a, self.grave)
        Alerta.objects.filter(pk=alerta.pk).update(revisada=True)
        self.assertTrue(self._una()["revisada"])

    def test_la_fecha_es_el_dia_local_y_no_el_utc(self):
        alerta = self._caso(self.c1a, self.grave)
        # 02:30 UTC del 10 de julio son las 22:30 del 9 de julio en Santiago (UTC-4 en invierno).
        creada = datetime.datetime(2026, 7, 10, 2, 30, tzinfo=datetime.timezone.utc)
        Alerta.objects.filter(pk=alerta.pk).update(fecha_creacion=creada)
        tarjeta = self._una()
        self.assertEqual(tarjeta["fecha"], datetime.date(2026, 7, 9))
        self.assertEqual(tarjeta["fecha_creacion"], creada)

    def test_conserva_el_orden_de_las_alertas_recibidas(self):
        primera = self._caso(self.c4b, self.grave)
        segunda = self._caso(self.c1a, self.leve)
        alertas = list(con_estado_anterior(alertas_vigentes(self.periodo)))  # curso I°A antes que IV°B
        self.assertEqual([t["id"] for t in tarjetas_alerta(reversed(alertas))],
                         [primera.pk, segunda.pk])

    def test_sin_alertas_devuelve_lista_vacia_sin_consultas(self):
        with self.assertNumQueries(0):
            self.assertEqual(tarjetas_alerta([]), [])

    def test_hace_dos_consultas_sin_importar_cuantas_alertas_haya(self):
        for indice in range(15):
            self._caso((self.c1a, self.c4b)[indice % 2], (self.grave, self.leve)[indice % 3 % 2])
        alertas = list(con_estado_anterior(alertas_vigentes(self.periodo)))
        with self.assertNumQueries(2):
            self.assertEqual(len(tarjetas_alerta(alertas)), 15)


class MensajeTests(TarjetasBase):
    def test_nombra_el_porcentaje_y_el_umbral_del_estado_inmediatamente_mejor(self):
        self._caso(self.c1a, self.grave, porcentaje=Decimal("72.00"))
        # Entre Grave (0) y Leve (75) no hay otro estado: el siguiente es Leve.
        self.assertEqual(self._una()["mensaje"], "La asistencia es 72%, por debajo del 75%.")

    def test_con_un_estado_intermedio_el_umbral_es_el_del_siguiente_no_el_del_mejor_de_todos(self):
        Estado.objects.create(nombre="Medio", umbral_minimo=40, es_no_ideal=True)
        self._caso(self.c1a, self.grave, porcentaje=Decimal("30.00"))
        self.assertEqual(self._una()["mensaje"], "La asistencia es 30%, por debajo del 40%.")

    def test_el_umbral_puede_llevar_decimales(self):
        Estado.objects.filter(pk=self.leve.pk).update(umbral_minimo=Decimal("87.50"))
        self._caso(self.c1a, self.grave, porcentaje=Decimal("72.50"))
        self.assertEqual(self._una()["mensaje"], "La asistencia es 72,5%, por debajo del 87,5%.")

    def test_el_estado_mas_alto_no_lleva_umbral(self):
        Estado.objects.filter(pk=self.bien.pk).delete()
        self._caso(self.c1a, self.leve, porcentaje=Decimal("80.00"))
        self.assertEqual(self._una()["mensaje"], "La asistencia es 80%.")

    def test_estados_con_el_mismo_umbral_usan_el_primer_umbral_mayor(self):
        Estado.objects.create(nombre="Igual", umbral_minimo=0, es_no_ideal=True)
        self._caso(self.c1a, self.grave, porcentaje=Decimal("10.00"))
        self.assertEqual(self._una()["mensaje"], "La asistencia es 10%, por debajo del 75%.")

    def test_sin_estado_de_asistencia_no_hay_porcentaje(self):
        self._caso(self.c1a, self.grave, porcentaje=None)
        tarjeta = self._una()
        self.assertEqual(tarjeta["porcentaje"], "sin datos")
        self.assertEqual(tarjeta["mensaje"], "Sin datos de asistencia.")

    def test_un_estado_que_dejo_de_emitir_sigue_teniendo_su_umbral_siguiente(self):
        self._caso(self.c1a, self.grave, porcentaje=Decimal("50.00"))
        Estado.objects.filter(pk=self.grave.pk).update(es_no_ideal=False)
        self.assertEqual(self._una()["mensaje"], "La asistencia es 50%, por debajo del 75%.")
