"""Consultas del filtro de niveles del listado: conteos por estado, niveles ofrecidos y estado anterior."""
import datetime
import itertools
import re
from pathlib import Path

from django.test import TestCase
from django.utils import timezone

from academico.models import Alumno, Curso, EstadoMatricula, Matricula, PeriodoAcademico
from alertas.models import Alerta, Estado, EstadoAlumno, HistorialEstadoAlumno
from alertas.queries import alerta_queries
from alertas.queries.alerta_queries import (
    alertas_vigentes,
    con_estado_anterior,
    cuentas_por_estado,
    niveles_del_filtro,
)

UN_DIA = datetime.timedelta(days=1)


class FiltroBase(TestCase):
    def setUp(self):
        self.hoy = timezone.localdate()
        self.periodo = self._periodo(self.hoy.year)
        self.c1a = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="A")
        self.c4b = Curso.objects.create(periodo=self.periodo, nivel=4, grupo="B")
        self.grave = Estado.objects.create(nombre="Grave", umbral_minimo=0, es_no_ideal=True, color="rojo")
        self.medio = Estado.objects.create(nombre="Medio", umbral_minimo=40, es_no_ideal=True, color="naranja")
        self.leve = Estado.objects.create(nombre="Leve", umbral_minimo=75, es_no_ideal=True, color="amarillo")
        self.bien = Estado.objects.create(nombre="Bien", umbral_minimo=90, es_no_ideal=False, color="verde")
        self._ruts = itertools.count(1)

    def _periodo(self, anio):
        return PeriodoAcademico.objects.create(
            anio=anio, fecha_inicio=self.hoy - 60 * UN_DIA, fecha_fin=self.hoy + 60 * UN_DIA,
        )

    def _caso(self, curso, estado, porcentaje=60, periodo=None):
        """Alumno con matrícula activa en `curso`, su EstadoAlumno y una alerta vigente en `estado`."""
        periodo = periodo or self.periodo
        alumno = Alumno.objects.create(nombre="Alumno", rut=f"{next(self._ruts):08d}-1")
        Matricula.objects.create(
            alumno=alumno, curso=curso, periodo=periodo,
            estado_matricula=EstadoMatricula.objects.get_or_create(nombre="vigente")[0],
            fecha_matricula=self.hoy - 30 * UN_DIA,
        )
        EstadoAlumno.objects.create(
            alumno=alumno, periodo=periodo, estado=estado, porcentaje_asistencia=porcentaje,
        )
        return Alerta.objects.create(alumno=alumno, periodo=periodo, estado=estado)

    def _historial(self, alerta, nuevo, anterior, **campos):
        return HistorialEstadoAlumno.objects.create(
            alumno=alerta.alumno, periodo=alerta.periodo, estado_nuevo=nuevo, estado_anterior=anterior,
            **campos,
        )


class CuentasPorEstadoTests(FiltroBase):
    def test_cuenta_las_alertas_de_cada_estado(self):
        for _ in range(3):
            self._caso(self.c1a, self.grave)
        for _ in range(2):
            self._caso(self.c4b, self.leve)
        cuentas = cuentas_por_estado(alertas_vigentes(self.periodo))
        self.assertEqual(cuentas, {self.grave.pk: 3, self.leve.pk: 2})

    def test_la_suma_es_el_total_aunque_el_orden_de_alertas_vigentes_use_varias_columnas(self):
        # Varios cursos, estados y porcentajes: si el orden de alertas_vigentes entrara al GROUP BY,
        # los estados se partirían en varias filas y el diccionario perdería cuentas.
        for indice in range(12):
            curso = (self.c1a, self.c4b)[indice % 2]
            estado = (self.grave, self.medio, self.leve)[indice % 3]
            self._caso(curso, estado, porcentaje=30 + indice)
        alertas = alertas_vigentes(self.periodo)
        cuentas = cuentas_por_estado(alertas)
        self.assertEqual(sum(cuentas.values()), alertas.count())
        self.assertEqual(cuentas, {self.grave.pk: 4, self.medio.pk: 4, self.leve.pk: 4})

    def test_respeta_los_filtros_de_la_consulta(self):
        self._caso(self.c1a, self.grave)
        self._caso(self.c4b, self.grave)
        self._caso(self.c4b, self.leve)
        solo_c4b = cuentas_por_estado(alertas_vigentes(self.periodo, cursos=[self.c4b]))
        self.assertEqual(solo_c4b, {self.grave.pk: 1, self.leve.pk: 1})

    def test_incluye_solo_alertas_vigentes(self):
        cerrada = self._caso(self.c1a, self.grave)
        Alerta.objects.filter(pk=cerrada.pk).update(fecha_cierre=timezone.now(), motivo_cierre="recuperado")
        self._caso(self.c1a, self.leve)
        self.assertEqual(cuentas_por_estado(alertas_vigentes(self.periodo)), {self.leve.pk: 1})

    def test_sin_alertas_devuelve_un_diccionario_vacio(self):
        self.assertEqual(cuentas_por_estado(alertas_vigentes(self.periodo)), {})

    def test_hace_una_sola_consulta(self):
        for indice in range(6):
            self._caso(self.c1a, (self.grave, self.leve)[indice % 2])
        alertas = alertas_vigentes(self.periodo)
        with self.assertNumQueries(1):
            cuentas_por_estado(alertas)


class NivelesDelFiltroTests(FiltroBase):
    def _nombres(self, cuentas):
        return [estado.nombre for estado in niveles_del_filtro(cuentas)]

    def test_son_los_estados_que_emiten_del_mas_grave_al_mas_leve(self):
        self.assertEqual(self._nombres({}), ["Grave", "Medio", "Leve"])

    def test_un_estado_que_emite_aparece_aunque_no_tenga_alertas(self):
        self.assertEqual(self._nombres({self.grave.pk: 2}), ["Grave", "Medio", "Leve"])

    def test_un_estado_ideal_sin_alertas_no_aparece(self):
        self.assertNotIn("Bien", self._nombres({self.grave.pk: 1}))

    def test_un_estado_que_dejo_de_emitir_aparece_mientras_tenga_alertas(self):
        Estado.objects.filter(pk=self.medio.pk).update(es_no_ideal=False)
        self.assertEqual(self._nombres({self.medio.pk: 3, self.grave.pk: 1}), ["Grave", "Medio", "Leve"])

    def test_un_estado_que_dejo_de_emitir_desaparece_cuando_se_queda_sin_alertas(self):
        Estado.objects.filter(pk=self.medio.pk).update(es_no_ideal=False)
        self.assertEqual(self._nombres({self.grave.pk: 1}), ["Grave", "Leve"])
        self.assertEqual(self._nombres({self.medio.pk: 0}), ["Grave", "Leve"])

    def test_ordena_por_umbral_y_desempata_por_id(self):
        igual = Estado.objects.create(nombre="Igual", umbral_minimo=40, es_no_ideal=True)
        self.assertEqual(self._nombres({}), ["Grave", "Medio", "Igual", "Leve"])
        self.assertLess(self.medio.pk, igual.pk)

    def test_devuelve_instancias_de_estado_con_color_y_hace_una_consulta(self):
        with self.assertNumQueries(1):
            niveles = niveles_del_filtro({})
        self.assertEqual([(e.nombre, e.color) for e in niveles],
                         [("Grave", "rojo"), ("Medio", "naranja"), ("Leve", "amarillo")])


class ConEstadoAnteriorTests(FiltroBase):
    def _anterior(self, alerta):
        return con_estado_anterior(alertas_vigentes(self.periodo)).get(pk=alerta.pk).estado_anterior_id

    def test_es_el_estado_anterior_del_ultimo_cambio_hacia_el_estado_de_la_alerta(self):
        alerta = self._caso(self.c1a, self.grave)
        self._historial(alerta, self.grave, self.leve)
        self.assertEqual(self._anterior(alerta), self.leve.pk)

    def test_sin_historial_es_none(self):
        alerta = self._caso(self.c1a, self.grave)
        self.assertIsNone(self._anterior(alerta))

    def test_un_primer_registro_sin_estado_anterior_es_none(self):
        alerta = self._caso(self.c1a, self.grave)
        self._historial(alerta, self.grave, None)
        self.assertIsNone(self._anterior(alerta))

    def test_con_varios_cambios_al_mismo_estado_gana_el_mas_reciente(self):
        alerta = self._caso(self.c1a, self.grave)
        ahora = timezone.now()
        viejo = self._historial(alerta, self.grave, self.leve)
        reciente = self._historial(alerta, self.grave, self.medio)
        HistorialEstadoAlumno.objects.filter(pk=viejo.pk).update(fecha_cambio=ahora - 5 * UN_DIA)
        HistorialEstadoAlumno.objects.filter(pk=reciente.pk).update(fecha_cambio=ahora - UN_DIA)
        self.assertEqual(self._anterior(alerta), self.medio.pk)

    def test_ignora_cambios_hacia_otros_estados_de_otros_alumnos_y_de_otros_periodos(self):
        alerta = self._caso(self.c1a, self.grave)
        otro = self._caso(self.c4b, self.grave)
        self._historial(alerta, self.medio, self.leve)         # hacia otro estado
        self._historial(otro, self.grave, self.leve)           # de otro alumno
        otro_periodo = self._periodo(self.hoy.year - 1)
        HistorialEstadoAlumno.objects.create(                  # de otro período
            alumno=alerta.alumno, periodo=otro_periodo, estado_nuevo=self.grave, estado_anterior=self.bien,
        )
        self.assertIsNone(self._anterior(alerta))
        self.assertEqual(self._anterior(otro), self.leve.pk)

    def test_no_duplica_ni_pierde_alertas_y_cabe_en_una_consulta(self):
        for indice in range(5):
            alerta = self._caso(self.c1a, self.grave)
            self._historial(alerta, self.grave, self.leve)
            self._historial(alerta, self.grave, self.medio)
        base = alertas_vigentes(self.periodo)
        anotadas = con_estado_anterior(base)
        self.assertEqual(anotadas.count(), base.count())
        with self.assertNumQueries(1):
            lista = list(anotadas)
        self.assertEqual(len(lista), 5)


class IndependenciaTests(TestCase):
    """El adaptador y las consultas no nombran roles ni estados."""

    MODULOS = ("services/tarjetas_alerta.py", "queries/alerta_queries.py")

    def test_no_nombran_roles_ni_estados(self):
        base = Path(alerta_queries.__file__).resolve().parent.parent
        for modulo in self.MODULOS:
            codigo = (base / modulo).read_text(encoding="utf-8").lower()
            for nombre in (
                "asistente social", "trabajadora social", "rector", "inspector", "profesor jefe",
                "óptimo", "adecuado", "atención", "crítico",
            ):
                with self.subTest(modulo=modulo, nombre=nombre):
                    self.assertIsNone(re.search(rf"\b{re.escape(nombre)}\b", codigo))
