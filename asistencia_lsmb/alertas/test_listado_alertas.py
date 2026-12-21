"""Listado de alertas: alcance, curso, rango, orden y niveles."""
import datetime
import itertools
import re
from pathlib import Path

from django.test import TestCase
from django.utils import timezone

from academico.models import Alumno, Curso, EstadoMatricula, Matricula, PeriodoAcademico
from alertas.models import (
    Alerta, Cargo, Cuenta, Estado, EstadoAlumno, Funcionario, FuncionarioCurso,
    HistorialEstadoAlumno, Rol,
)
from alertas.services import listado_alertas
from alertas.services.listado_alertas import armar_listado, fecha_desde, opciones_curso
from alertas.services.tarjetas_alerta import tarjetas_alerta

UN_DIA = datetime.timedelta(days=1)


class ListadoBase(TestCase):
    def setUp(self):
        self.ahora = timezone.now()
        self.hoy = timezone.localdate(self.ahora)
        self.periodo = PeriodoAcademico.objects.create(
            anio=self.hoy.year, fecha_inicio=self.hoy - 200 * UN_DIA, fecha_fin=self.hoy + 100 * UN_DIA,
        )
        # Creados fuera de orden, para probar el orden por (nivel, grupo).
        self.c4b = Curso.objects.create(periodo=self.periodo, nivel=4, grupo="B")
        self.c1a = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="A")
        self.c2c = Curso.objects.create(periodo=self.periodo, nivel=2, grupo="C")
        self.grave = Estado.objects.create(nombre="Grave", umbral_minimo=0, es_no_ideal=True, color="rojo")
        self.medio = Estado.objects.create(nombre="Medio", umbral_minimo=40, es_no_ideal=True, color="naranja")
        self.leve = Estado.objects.create(nombre="Leve", umbral_minimo=75, es_no_ideal=True, color="amarillo")
        self.bien = Estado.objects.create(nombre="Bien", umbral_minimo=90, es_no_ideal=False, color="verde")
        cargo = Cargo.objects.create(nombre="Cargo de prueba")
        self.rol_todos = Rol.objects.create(nombre="Rol todos", alcance=Rol.ALCANCE_TODOS)
        self.rol_pocos = Rol.objects.create(nombre="Rol pocos", alcance=Rol.ALCANCE_SELECCIONADOS)
        self.todos = self._funcionario(cargo, 1, self.rol_todos)
        self.pocos = self._funcionario(cargo, 2, self.rol_pocos)
        FuncionarioCurso.objects.create(funcionario=self.pocos, curso=self.c1a)
        self.sin_cuenta = self._funcionario(cargo, 3, None)
        self._ruts = itertools.count(1)

    def _funcionario(self, cargo, n, rol):
        funcionario = Funcionario.objects.create(
            cargo=cargo, rut=f"{n}0000000-{n}", nombre=f"Funcionario {n}", email=f"f{n}@liceo.cl",
        )
        if rol is not None:
            Cuenta.objects.create(funcionario=funcionario, rol=rol)
        return funcionario

    def _caso(self, curso, estado, dias=0, porcentaje=50, anterior=None):
        """Alerta vigente creada hace `dias` días (mismo instante del día) de un alumno matriculado en `curso`."""
        alumno = Alumno.objects.create(nombre="Alumno", rut=f"{next(self._ruts):08d}-1")
        Matricula.objects.create(
            alumno=alumno, curso=curso, periodo=self.periodo,
            estado_matricula=EstadoMatricula.objects.get_or_create(nombre="vigente")[0],
            fecha_matricula=self.hoy - 150 * UN_DIA,
        )
        EstadoAlumno.objects.create(
            alumno=alumno, periodo=self.periodo, estado=estado, porcentaje_asistencia=porcentaje,
        )
        if anterior is not None:
            HistorialEstadoAlumno.objects.create(
                alumno=alumno, periodo=self.periodo, estado_nuevo=estado, estado_anterior=anterior,
            )
        alerta = Alerta.objects.create(alumno=alumno, periodo=self.periodo, estado=estado)
        Alerta.objects.filter(pk=alerta.pk).update(fecha_creacion=self.ahora - dias * UN_DIA)
        return alerta

    def _listar(self, funcionario=None, **kwargs):
        return armar_listado(funcionario or self.todos, self.periodo, hoy=self.hoy, **kwargs)

    def _ids(self, listado):
        return [alerta.pk for alerta in listado.alertas]


class AlcanceTests(ListadoBase):
    def test_un_rol_con_todos_los_cursos_ve_todas_las_alertas(self):
        a = self._caso(self.c1a, self.grave)
        b = self._caso(self.c4b, self.leve)
        self.assertEqual(set(self._ids(self._listar())), {a.pk, b.pk})

    def test_un_rol_acotado_solo_ve_las_alertas_de_sus_cursos(self):
        propia = self._caso(self.c1a, self.grave)
        self._caso(self.c4b, self.grave)
        self.assertEqual(self._ids(self._listar(self.pocos)), [propia.pk])

    def test_sin_cuenta_activa_no_ve_nada_y_solo_ofrece_todos_los_cursos(self):
        self._caso(self.c1a, self.grave)
        listado = self._listar(self.sin_cuenta)
        self.assertEqual(self._ids(listado), [])
        self.assertEqual(listado.opciones_curso, [("todos", "Todos los cursos")])
        # Los niveles que emiten alerta se ofrecen igual, con cuenta 0.
        self.assertEqual([n["cuenta"] for n in listado.niveles], [0, 0, 0])

    def test_sin_funcionario_o_sin_periodo_no_hay_alertas(self):
        self._caso(self.c1a, self.grave)
        self.assertEqual(self._ids(armar_listado(None, self.periodo, hoy=self.hoy)), [])
        self.assertEqual(self._ids(armar_listado(self.todos, None, hoy=self.hoy)), [])

    def test_las_pastillas_solo_cuentan_las_alertas_del_alcance(self):
        self._caso(self.c1a, self.grave)
        self._caso(self.c4b, self.grave)
        self.assertEqual(self._listar(self.pocos).niveles[0]["cuenta"], 1)
        self.assertEqual(self._listar(self.todos).niveles[0]["cuenta"], 2)


class OpcionesDeCursoTests(ListadoBase):
    def test_el_valor_es_el_id_y_van_por_nivel_y_grupo(self):
        listado = self._listar()
        self.assertEqual(listado.opciones_curso, [
            ("todos", "Todos los cursos"),
            (str(self.c1a.pk), "I° Medio A"),
            (str(self.c2c.pk), "II° Medio C"),
            (str(self.c4b.pk), "IV° Medio B"),
        ])

    def test_solo_ofrece_los_cursos_del_alcance(self):
        self.assertEqual(self._listar(self.pocos).opciones_curso,
                         [("todos", "Todos los cursos"), (str(self.c1a.pk), "I° Medio A")])

    def test_no_ofrece_cursos_de_otros_periodos(self):
        otro = PeriodoAcademico.objects.create(
            anio=self.hoy.year - 1, fecha_inicio=self.hoy - 600 * UN_DIA, fecha_fin=self.hoy - 300 * UN_DIA,
        )
        Curso.objects.create(periodo=otro, nivel=3, grupo="A")
        self.assertEqual(len(self._listar().opciones_curso), 4)

    def test_opciones_curso_acepta_cualquier_queryset(self):
        self.assertEqual(opciones_curso(Curso.objects.none()), [("todos", "Todos los cursos")])


class FiltroPorCursoTests(ListadoBase):
    def setUp(self):
        super().setUp()
        self.en_1a = self._caso(self.c1a, self.grave)
        self.en_4b = self._caso(self.c4b, self.grave)

    def test_un_curso_del_alcance_filtra(self):
        listado = self._listar(curso=str(self.c4b.pk))
        self.assertEqual(self._ids(listado), [self.en_4b.pk])
        self.assertEqual(listado.curso_actual, str(self.c4b.pk))

    def test_acepta_el_id_como_entero(self):
        self.assertEqual(self._ids(self._listar(curso=self.c4b.pk)), [self.en_4b.pk])

    def test_todos_o_ausente_no_filtra(self):
        for curso in ("todos", None):
            with self.subTest(curso=curso):
                listado = self._listar(curso=curso)
                self.assertEqual(set(self._ids(listado)), {self.en_1a.pk, self.en_4b.pk})
                self.assertEqual(listado.curso_actual, "todos")

    def test_un_valor_invalido_o_fuera_del_alcance_equivale_a_todos(self):
        # El último existe, pero este funcionario no lo ve.
        for curso in ("abc", "999999", "", "4b", str(self.c4b.pk)):
            with self.subTest(curso=curso):
                listado = self._listar(self.pocos, curso=curso)
                self.assertEqual(self._ids(listado), [self.en_1a.pk])
                self.assertEqual(listado.curso_actual, "todos")

    def test_las_pastillas_respetan_el_curso(self):
        listado = self._listar(curso=str(self.c1a.pk))
        self.assertEqual(listado.niveles[0]["cuenta"], 1)


class RangoTests(ListadoBase):
    def setUp(self):
        super().setUp()
        self.hace = {dias: self._caso(self.c1a, self.grave, dias=dias) for dias in (0, 6, 7, 8, 29, 30, 31, 400)}

    def _con(self, **kwargs):
        return {dias for dias, alerta in self.hace.items() if alerta.pk in self._ids(self._listar(**kwargs))}

    def test_por_defecto_son_los_ultimos_30_dias_inclusive(self):
        self.assertEqual(self._con(), {0, 6, 7, 8, 29, 30})
        self.assertEqual(self._con(rango="30d"), {0, 6, 7, 8, 29, 30})

    def test_siete_dias_incluye_el_dia_hoy_menos_siete(self):
        self.assertEqual(self._con(rango="7d"), {0, 6, 7})

    def test_todas_no_pierde_ninguna_vigente(self):
        self.assertEqual(self._con(rango="todas"), set(self.hace))

    def test_un_rango_desconocido_equivale_a_30_dias(self):
        self.assertEqual(self._con(rango="quincena"), {0, 6, 7, 8, 29, 30})

    def test_las_pastillas_respetan_el_rango(self):
        self.assertEqual(self._listar(rango="7d").niveles[0]["cuenta"], 3)
        self.assertEqual(self._listar(rango="todas").niveles[0]["cuenta"], 8)

    def test_el_rango_usa_el_dia_local_y_no_el_utc(self):
        # 22:00 locales de hace 8 días son las 01:00 o 02:00 UTC de hace 7 días: por el día local
        # queda fuera de "7d" (el primer día es hoy - 7); por el día UTC entraría.
        fuera = self._caso(self.c2c, self.grave)
        noche = timezone.make_aware(
            datetime.datetime.combine(self.hoy - 8 * UN_DIA, datetime.time(22, 0))
        )
        Alerta.objects.filter(pk=fuera.pk).update(fecha_creacion=noche)
        # 00:30 locales de hace 7 días: el día local es el primero del rango (por UTC también).
        dentro = self._caso(self.c2c, self.grave)
        madrugada = timezone.make_aware(
            datetime.datetime.combine(self.hoy - 7 * UN_DIA, datetime.time(0, 30))
        )
        Alerta.objects.filter(pk=dentro.pk).update(fecha_creacion=madrugada)
        ids = self._ids(self._listar(rango="7d", curso=str(self.c2c.pk)))
        self.assertEqual(ids, [dentro.pk])


class FechaDesdeTests(TestCase):
    def test_cada_rango_con_una_fecha_fija(self):
        miercoles = datetime.date(2026, 3, 18)
        self.assertEqual(miercoles.weekday(), 2)
        casos = {
            "30d": datetime.date(2026, 2, 16),
            "7d": datetime.date(2026, 3, 11),
            "mes": datetime.date(2026, 3, 1),
            "semana": datetime.date(2026, 3, 16),  # lunes
            "todas": None,
            "otro": datetime.date(2026, 2, 16),
        }
        for rango, esperado in casos.items():
            with self.subTest(rango=rango):
                self.assertEqual(fecha_desde(rango, miercoles), esperado)

    def test_en_lunes_la_semana_empieza_hoy_y_el_dia_1_el_mes_tambien(self):
        self.assertEqual(fecha_desde("semana", datetime.date(2026, 3, 16)), datetime.date(2026, 3, 16))
        self.assertEqual(fecha_desde("mes", datetime.date(2026, 3, 1)), datetime.date(2026, 3, 1))


class OrdenTests(ListadoBase):
    def test_recientes_primero_por_defecto_y_antiguos_primero(self):
        vieja = self._caso(self.c1a, self.grave, dias=10)
        media = self._caso(self.c1a, self.grave, dias=5)
        nueva = self._caso(self.c1a, self.grave, dias=1)
        self.assertEqual(self._ids(self._listar()), [nueva.pk, media.pk, vieja.pk])
        self.assertEqual(self._ids(self._listar(orden="recientes")), [nueva.pk, media.pk, vieja.pk])
        self.assertEqual(self._ids(self._listar(orden="antiguos")), [vieja.pk, media.pk, nueva.pk])

    def test_un_orden_desconocido_equivale_a_recientes(self):
        vieja = self._caso(self.c1a, self.grave, dias=10)
        nueva = self._caso(self.c1a, self.grave, dias=1)
        self.assertEqual(self._ids(self._listar(orden="x")), [nueva.pk, vieja.pk])

    def test_el_mismo_instante_se_desempata_por_id_y_el_orden_es_estable(self):
        primera = self._caso(self.c1a, self.grave, dias=3)
        segunda = self._caso(self.c4b, self.leve, dias=3)
        primera.refresh_from_db()
        Alerta.objects.filter(pk=segunda.pk).update(fecha_creacion=primera.fecha_creacion)
        self.assertEqual(self._ids(self._listar(orden="recientes")), [segunda.pk, primera.pk])
        self.assertEqual(self._ids(self._listar(orden="antiguos")), [primera.pk, segunda.pk])


class NivelesTests(ListadoBase):
    def setUp(self):
        super().setUp()
        for _ in range(3):
            self._caso(self.c1a, self.grave)
        for _ in range(2):
            self._caso(self.c4b, self.medio)
        self._caso(self.c4b, self.leve)

    def _cuentas(self, listado):
        return {nivel["nombre"]: nivel["cuenta"] for nivel in listado.niveles}

    def test_una_pastilla_por_nivel_del_mas_grave_al_mas_leve_con_su_cuenta(self):
        listado = self._listar()
        self.assertEqual([n["nombre"] for n in listado.niveles], ["Grave", "Medio", "Leve"])
        self.assertEqual(self._cuentas(listado), {"Grave": 3, "Medio": 2, "Leve": 1})
        self.assertEqual(listado.niveles_activos, [])
        self.assertTrue(all(not n["activo"] for n in listado.niveles))

    def test_cada_pastilla_trae_id_color_y_clases_de_tailwind(self):
        grave = self._listar().niveles[0]
        self.assertEqual((grave["id"], grave["color"]), (self.grave.pk, "rojo"))
        self.assertEqual(
            set(grave["clases"]), {"fondo", "texto", "borde", "cuenta", "punto"},
        )
        self.assertEqual(grave["clases"]["fondo"], "bg-rojo-fondo")

    def test_un_nivel_gris_usa_las_clases_de_gris(self):
        Estado.objects.filter(pk=self.leve.pk).update(color="gris")
        leve = self._listar().niveles[2]
        self.assertEqual(leve["color"], "gris")
        self.assertEqual(leve["clases"]["fondo"], "bg-gris-claro")

    def test_activar_niveles_filtra_las_alertas_pero_no_las_cuentas(self):
        listado = self._listar(niveles=[self.medio.pk])
        self.assertEqual(len(self._ids(listado)), 2)
        self.assertEqual(self._cuentas(listado), {"Grave": 3, "Medio": 2, "Leve": 1})
        self.assertEqual(listado.niveles_activos, [self.medio.pk])
        self.assertEqual([n["nombre"] for n in listado.niveles if n["activo"]], ["Medio"])

    def test_varios_niveles_suman_y_los_activos_salen_del_mas_grave_al_mas_leve(self):
        listado = self._listar(niveles=[self.leve.pk, self.grave.pk])
        self.assertEqual(len(self._ids(listado)), 4)
        self.assertEqual(listado.niveles_activos, [self.grave.pk, self.leve.pk])

    def test_se_ignoran_los_niveles_que_el_filtro_no_ofrece(self):
        # Un estado ideal, un id inexistente y un valor que no es entero.
        listado = self._listar(niveles=[self.bien.pk, 999999, "x", None, self.leve.pk])
        self.assertEqual(listado.niveles_activos, [self.leve.pk])
        self.assertEqual(len(self._ids(listado)), 1)

    def test_con_solo_niveles_invalidos_se_muestran_todos(self):
        listado = self._listar(niveles=[self.bien.pk, 999999])
        self.assertEqual(len(self._ids(listado)), 6)
        self.assertEqual(listado.niveles_activos, [])

    def test_la_suma_de_las_pastillas_es_el_total_de_las_alertas_sin_filtro_de_nivel(self):
        listado = self._listar(rango="todas")
        self.assertEqual(sum(n["cuenta"] for n in listado.niveles), len(self._ids(listado)))

    def test_un_nivel_que_dejo_de_emitir_aparece_mientras_tenga_alertas(self):
        Estado.objects.filter(pk=self.medio.pk).update(es_no_ideal=False)
        listado = self._listar(niveles=[self.medio.pk])
        self.assertEqual([n["nombre"] for n in listado.niveles], ["Grave", "Medio", "Leve"])
        self.assertEqual(len(self._ids(listado)), 2)

    def test_un_nivel_que_dejo_de_emitir_y_no_tiene_alertas_no_aparece(self):
        Estado.objects.filter(pk=self.leve.pk).update(es_no_ideal=False)
        Alerta.objects.filter(estado=self.leve).delete()
        listado = self._listar(niveles=[self.leve.pk])
        self.assertEqual([n["nombre"] for n in listado.niveles], ["Grave", "Medio"])
        self.assertEqual(listado.niveles_activos, [])

    def test_las_alertas_cerradas_no_cuentan(self):
        cerrada = Alerta.objects.filter(estado=self.leve).get()
        Alerta.objects.filter(pk=cerrada.pk).update(fecha_cierre=timezone.now(), motivo_cierre="recuperado")
        self.assertEqual(self._cuentas(self._listar())["Leve"], 0)


class EstadoAnteriorYTarjetasTests(ListadoBase):
    def test_las_alertas_traen_el_estado_anterior_y_se_convierten_en_tarjetas(self):
        con = self._caso(self.c1a, self.grave, porcentaje=30, anterior=self.leve)
        self._caso(self.c4b, self.leve, porcentaje=80)
        tarjetas = {t["id"]: t for t in tarjetas_alerta(self._listar().alertas)}
        self.assertEqual(tarjetas[con.pk]["nivel_anterior"], "Leve")
        self.assertEqual(tarjetas[con.pk]["mensaje"], "La asistencia es 30%, por debajo del 40%.")
        self.assertEqual(
            [t["nivel_anterior"] for t in tarjetas.values() if t["id"] != con.pk], [None],
        )


class ConsultasTests(ListadoBase):
    def _consultas(self):
        # Todo lo que hace falta para dibujar una página de 9 tarjetas.
        from django.core.paginator import Paginator
        listado = self._listar(niveles=[self.grave.pk, self.leve.pk])
        pagina = Paginator(listado.alertas, 9).get_page(1)
        return tarjetas_alerta(pagina.object_list)

    def _contar(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as contexto:
            self._consultas()
        return len(contexto.captured_queries)

    def test_el_numero_de_consultas_no_crece_con_las_alertas(self):
        for indice in range(4):
            self._caso((self.c1a, self.c4b)[indice % 2], (self.grave, self.leve)[indice % 2])
        pocas = self._contar()
        for indice in range(40):
            self._caso((self.c1a, self.c4b, self.c2c)[indice % 3], (self.grave, self.medio, self.leve)[indice % 3])
        self.assertEqual(self._contar(), pocas)
        self.assertLessEqual(pocas, 10)


class IndependenciaTests(TestCase):
    def test_no_nombra_roles_ni_estados(self):
        codigo = Path(listado_alertas.__file__).read_text(encoding="utf-8").lower()
        for nombre in (
            "asistente social", "trabajadora social", "rector", "inspector", "profesor jefe",
            "óptimo", "adecuado", "atención", "crítico",
        ):
            with self.subTest(nombre=nombre):
                self.assertIsNone(re.search(rf"\b{re.escape(nombre)}\b", codigo))
