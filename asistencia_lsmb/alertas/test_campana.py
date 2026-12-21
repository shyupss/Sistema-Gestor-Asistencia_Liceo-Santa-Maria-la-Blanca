"""Campana del header: alertas_recientes, alertas_nuevas, datos_campana, marcar_vistas y POST /alertas/campana/vistas/.

Las fechas son relativas a ahora, así que los tests no dependen del día en que se corren. Los estados tienen nombres
arbitrarios: solo importan es_no_ideal, umbral_minimo y color.
"""
import datetime
import itertools
import json
import re
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from academico.models import Alumno, Curso, EstadoMatricula, Matricula, PeriodoAcademico
from alertas.models import (
    Alerta, Cargo, Cuenta, Estado, EstadoAlumno, Funcionario, FuncionarioCurso, HistorialEstadoAlumno, Rol,
)
from alertas.queries import campana_queries
from alertas.queries.campana_queries import LIMITE_PANEL, alertas_nuevas, alertas_recientes
from alertas.services import campana_service
from alertas.services.campana_service import datos_campana, marcar_vistas
from alertas.views import campana as campana_views
from inicio.test_utils import autenticar_funcionario

UN_DIA = datetime.timedelta(days=1)
UNA_HORA = datetime.timedelta(hours=1)
CORREO = "funcionario1@liceo.cl"


class CampanaBase(TestCase):
    def setUp(self):
        self.ahora = timezone.now()
        self.hoy = timezone.localdate(self.ahora)
        self.periodo = PeriodoAcademico.objects.create(
            anio=self.hoy.year, fecha_inicio=self.hoy - 60 * UN_DIA, fecha_fin=self.hoy + 60 * UN_DIA,
        )
        self.curso_a = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="A")
        self.curso_b = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="B")
        self.grave = Estado.objects.create(nombre="Grave", umbral_minimo=0, es_no_ideal=True, color="rojo")
        self.leve = Estado.objects.create(nombre="Leve", umbral_minimo=70, es_no_ideal=True, color="amarillo")
        self.bien = Estado.objects.create(nombre="Bien", umbral_minimo=90, es_no_ideal=False, color="verde")
        self.cargo = Cargo.objects.create(nombre="Cargo de los tests de la campana")
        self._ruts = itertools.count(1)

    def _alumno(self, nombre="Alumno"):
        return Alumno.objects.create(nombre=nombre, rut=f"{next(self._ruts):08d}-1")

    def _matricula(self, alumno, curso):
        return Matricula.objects.create(
            alumno=alumno, curso=curso, periodo=curso.periodo,
            estado_matricula=EstadoMatricula.objects.get_or_create(nombre="vigente")[0],
            fecha_matricula=self.hoy - 30 * UN_DIA,
        )

    def _caso(self, curso=None, estado=None, porcentaje=60, creada=None, nombre="Alumno", **campos):
        """Alumno con matrícula activa, su EstadoAlumno y una alerta vigente creada en `creada` (por defecto, ahora)."""
        estado = estado or self.leve
        alumno = self._alumno(nombre)
        self._matricula(alumno, curso or self.curso_a)
        EstadoAlumno.objects.create(
            alumno=alumno, periodo=self.periodo, estado=estado, porcentaje_asistencia=porcentaje,
        )
        alerta = Alerta.objects.create(alumno=alumno, periodo=self.periodo, estado=estado, **campos)
        # fecha_creacion es auto_now_add: solo un UPDATE permite fijarla
        Alerta.objects.filter(pk=alerta.pk).update(fecha_creacion=creada or self.ahora)
        alerta.refresh_from_db()
        return alerta

    def _historial(self, alumno, nuevo, anterior, fecha):
        cambio = HistorialEstadoAlumno.objects.create(
            alumno=alumno, periodo=self.periodo, estado_nuevo=nuevo, estado_anterior=anterior,
        )
        HistorialEstadoAlumno.objects.filter(pk=cambio.pk).update(fecha_cambio=fecha)
        return cambio

    def _funcionario(self, numero=1, alcance=Rol.ALCANCE_TODOS, cursos=(), vistas_hasta=None):
        rol = Rol.objects.create(nombre=f"Rol de la campana {numero}", alcance=alcance)
        funcionario = Funcionario.objects.create(
            cargo=self.cargo, rut=f"{numero}2222222-{numero}", nombre=f"Funcionario {numero}",
            email=f"funcionario{numero}@liceo.cl",
        )
        Cuenta.objects.create(funcionario=funcionario, rol=rol)
        for curso in cursos:
            FuncionarioCurso.objects.create(funcionario=funcionario, curso=curso)
        if vistas_hasta is not None:
            Funcionario.objects.filter(pk=funcionario.pk).update(alertas_vistas_hasta=vistas_hasta)
            funcionario.refresh_from_db()
        return funcionario

    @staticmethod
    def _marca(funcionario):
        return Funcionario.objects.get(pk=funcionario.pk).alertas_vistas_hasta


class FuncionarioNuevoTests(CampanaBase):
    def test_un_funcionario_nuevo_parte_al_dia(self):
        antes = timezone.now()
        funcionario = self._funcionario()
        self.assertGreaterEqual(self._marca(funcionario), antes)
        self.assertLessEqual(self._marca(funcionario), timezone.now())

    def test_el_campo_no_aparece_en_los_formularios(self):
        self.assertFalse(Funcionario._meta.get_field("alertas_vistas_hasta").editable)


class AlertasRecientesTests(CampanaBase):
    def test_orden_por_fecha_de_creacion_descendente_y_luego_pk(self):
        antigua = self._caso(creada=self.ahora - 3 * UN_DIA, nombre="Antigua")
        reciente = self._caso(creada=self.ahora - UNA_HORA, nombre="Reciente")
        empate_1 = self._caso(creada=self.ahora - 2 * UN_DIA, nombre="Empate 1")
        empate_2 = self._caso(creada=self.ahora - 2 * UN_DIA, nombre="Empate 2")
        self.assertEqual(
            [alerta.pk for alerta in alertas_recientes(self.periodo)],
            [reciente.pk, empate_2.pk, empate_1.pk, antigua.pk],
        )

    def test_incluye_las_revisadas_y_excluye_las_cerradas(self):
        sin_revisar = self._caso(creada=self.ahora - 3 * UNA_HORA, nombre="Sin revisar")
        revisada = self._caso(creada=self.ahora - 2 * UNA_HORA, revisada=True, nombre="Revisada")
        self._caso(creada=self.ahora - UNA_HORA, fecha_cierre=self.ahora, motivo_cierre="recuperado", nombre="Cerrada")
        self.assertEqual(
            [alerta.pk for alerta in alertas_recientes(self.periodo)], [revisada.pk, sin_revisar.pk],
        )

    def test_respeta_el_alcance_de_cursos(self):
        en_a = self._caso(self.curso_a, nombre="En A")
        self._caso(self.curso_b, nombre="En B")
        self.assertEqual(
            [alerta.pk for alerta in alertas_recientes(self.periodo, cursos=[self.curso_a])], [en_a.pk],
        )

    def test_estado_anterior_es_el_del_cambio_mas_reciente_hacia_el_estado_de_la_alerta(self):
        con_historial = self._caso(estado=self.grave, nombre="Con historial")
        sin_anterior = self._caso(estado=self.grave, nombre="Primer estado")
        sin_historial = self._caso(estado=self.grave, nombre="Sin historial")
        alumno = con_historial.alumno
        self._historial(alumno, self.grave, self.bien, self.ahora - 5 * UN_DIA)
        self._historial(alumno, self.grave, self.leve, self.ahora - UN_DIA)  # el más reciente hacia "Grave"
        self._historial(alumno, self.leve, self.grave, self.ahora)           # hacia otro estado: se ignora
        self._historial(sin_anterior.alumno, self.grave, None, self.ahora - 2 * UN_DIA)
        por_id = {alerta.pk: alerta for alerta in alertas_recientes(self.periodo)}
        self.assertEqual(por_id[con_historial.pk].estado_anterior_id, self.leve.pk)
        self.assertIsNone(por_id[sin_anterior.pk].estado_anterior_id)
        self.assertIsNone(por_id[sin_historial.pk].estado_anterior_id)

    def test_una_alerta_de_un_nivel_que_ya_no_emite_sigue_en_el_panel(self):
        """D3: apagar "emite alerta" no cierra las vigentes, y la campana las sigue mostrando."""
        alerta = self._caso(estado=self.grave)
        Estado.objects.filter(pk=self.grave.pk).update(es_no_ideal=False)
        self.assertEqual([a.pk for a in alertas_recientes(self.periodo)], [alerta.pk])


class AlertasNuevasTests(CampanaBase):
    def test_cuenta_solo_las_sin_revisar_creadas_despues_de_la_marca(self):
        marca = self.ahora - 2 * UN_DIA
        nueva = self._caso(creada=self.ahora - UN_DIA, nombre="Nueva")
        self._caso(creada=marca - UNA_HORA, nombre="Anterior a la marca")
        self._caso(creada=marca, nombre="En la marca exacta")
        self._caso(creada=self.ahora - UNA_HORA, revisada=True, nombre="Revisada por otro")
        self._caso(creada=self.ahora, fecha_cierre=self.ahora, motivo_cierre="recuperado", nombre="Cerrada")
        self.assertEqual([alerta.pk for alerta in alertas_nuevas(self.periodo, marca)], [nueva.pk])

    def test_respeta_el_alcance_de_cursos(self):
        marca = self.ahora - UN_DIA
        self._caso(self.curso_a, creada=self.ahora - UNA_HORA, nombre="En A")
        self._caso(self.curso_b, creada=self.ahora - UNA_HORA, nombre="En B")
        self.assertEqual(alertas_nuevas(self.periodo, marca).count(), 2)
        self.assertEqual(alertas_nuevas(self.periodo, marca, cursos=[self.curso_b]).count(), 1)


class DatosCampanaTests(CampanaBase):
    def test_sin_periodo_devuelve_la_campana_vacia(self):
        ahora = datetime.datetime(1990, 6, 1, tzinfo=datetime.timezone.utc)
        self.assertEqual(datos_campana(None, ahora=ahora), {"pendientes": 0, "corte": ahora, "alertas": []})

    def test_contrato_de_cada_alerta(self):
        # 22:30 hora local: en UTC ya es el día siguiente (la fecha debe ser la local)
        creada = timezone.make_aware(datetime.datetime.combine(self.hoy - 2 * UN_DIA, datetime.time(22, 30)))
        alerta = self._caso(
            self.curso_b, estado=self.grave, porcentaje=Decimal("72.50"), creada=creada, nombre="Ana Pérez",
        )
        self._historial(alerta.alumno, self.grave, self.leve, creada - UNA_HORA)
        funcionario = self._funcionario(vistas_hasta=creada - UN_DIA)
        datos = datos_campana(funcionario, ahora=self.ahora)
        self.assertEqual(datos["pendientes"], 1)
        self.assertEqual(datos["corte"], self.ahora)
        self.assertEqual(datos["alertas"], [{
            "id": alerta.pk,
            "nueva": True,
            "alumno": {"id": alerta.alumno_id, "nombre": "Ana Pérez", "rut": alerta.alumno.rut},
            "curso": {"nivel_romano": "I", "grupo": "B"},
            "nivel": {"nombre": "Grave", "color": "rojo"},
            "nivel_anterior": "Leve",
            "porcentaje": "72,5%",
            "fecha": self.hoy - 2 * UN_DIA,
        }])

    def test_el_porcentaje_se_muestra_sin_decimales_cuando_es_entero(self):
        funcionario = self._funcionario(vistas_hasta=self.ahora - UN_DIA)
        redondo = self._caso(porcentaje=Decimal("72.00"), creada=self.ahora - UNA_HORA, nombre="Redondo")
        con_decimal = self._caso(porcentaje=Decimal("72.50"), creada=self.ahora - 2 * UNA_HORA, nombre="Con decimal")
        por_id = {a["id"]: a["porcentaje"] for a in datos_campana(funcionario, ahora=self.ahora)["alertas"]}
        self.assertEqual(por_id, {redondo.pk: "72%", con_decimal.pk: "72,5%"})

    def test_nueva_exige_sin_revisar_y_posterior_a_la_marca(self):
        marca = self.ahora - 2 * UN_DIA
        funcionario = self._funcionario(vistas_hasta=marca)
        nueva = self._caso(creada=self.ahora - UNA_HORA, nombre="Nueva")
        revisada = self._caso(creada=self.ahora - 2 * UNA_HORA, revisada=True, nombre="Revisada")
        vieja = self._caso(creada=marca - UN_DIA, nombre="Vieja")
        datos = datos_campana(funcionario, ahora=self.ahora)
        self.assertEqual(
            {alerta["id"]: alerta["nueva"] for alerta in datos["alertas"]},
            {nueva.pk: True, revisada.pk: False, vieja.pk: False},
        )
        self.assertEqual(datos["pendientes"], 1)

    def test_el_badge_cuenta_todas_pero_el_panel_solo_las_mas_recientes(self):
        funcionario = self._funcionario(vistas_hasta=self.ahora - 5 * UN_DIA)
        for i in range(LIMITE_PANEL + 2):
            self._caso(creada=self.ahora - i * UNA_HORA, nombre=f"Alumno {i}")
        datos = datos_campana(funcionario, ahora=self.ahora)
        self.assertEqual(datos["pendientes"], LIMITE_PANEL + 2)
        self.assertEqual(len(datos["alertas"]), LIMITE_PANEL)
        self.assertTrue(all(alerta["nueva"] for alerta in datos["alertas"]))

    def test_el_panel_va_de_la_mas_reciente_a_la_mas_antigua(self):
        funcionario = self._funcionario(vistas_hasta=self.ahora - 5 * UN_DIA)
        vieja = self._caso(creada=self.ahora - 3 * UN_DIA, nombre="Vieja")
        nueva = self._caso(creada=self.ahora - UNA_HORA, nombre="Nueva")
        datos = datos_campana(funcionario, ahora=self.ahora)
        self.assertEqual([alerta["id"] for alerta in datos["alertas"]], [nueva.pk, vieja.pk])

    def test_con_funcionario_solo_ve_los_cursos_de_su_alcance(self):
        funcionario = self._funcionario(
            alcance=Rol.ALCANCE_SELECCIONADOS, cursos=[self.curso_a], vistas_hasta=self.ahora - UN_DIA,
        )
        en_a = self._caso(self.curso_a, creada=self.ahora - UNA_HORA, nombre="En A")
        self._caso(self.curso_b, creada=self.ahora - UNA_HORA, nombre="En B")
        datos = datos_campana(funcionario, ahora=self.ahora)
        self.assertEqual([alerta["id"] for alerta in datos["alertas"]], [en_a.pk])
        self.assertEqual(datos["pendientes"], 1)

    def test_funcionario_sin_acceso_no_ve_nada(self):
        funcionario = self._funcionario(vistas_hasta=self.ahora - UN_DIA)
        Cuenta.objects.filter(funcionario=funcionario).update(activo=False)
        self._caso(creada=self.ahora - UNA_HORA)
        datos = datos_campana(funcionario, ahora=self.ahora)
        self.assertEqual((datos["pendientes"], datos["alertas"]), (0, []))

    def test_sin_funcionario_ve_todas_y_ninguna_es_nueva(self):
        en_a = self._caso(self.curso_a, nombre="En A")
        en_b = self._caso(self.curso_b, nombre="En B")
        datos = datos_campana(None, ahora=self.ahora)
        self.assertEqual(datos["pendientes"], 0)
        self.assertEqual({alerta["id"] for alerta in datos["alertas"]}, {en_a.pk, en_b.pk})
        self.assertFalse(any(alerta["nueva"] for alerta in datos["alertas"]))

    def test_las_consultas_no_dependen_de_la_cantidad_de_alertas(self):
        funcionario = self._funcionario(vistas_hasta=self.ahora - UN_DIA)

        def agregar(i):
            alerta = self._caso(creada=self.ahora - i * UNA_HORA, nombre=f"Alumno {i}")
            self._historial(alerta.alumno, self.leve, self.bien, self.ahora - UN_DIA)

        for i in range(2):
            agregar(i)
        with CaptureQueriesContext(connection) as pocas:
            datos_campana(funcionario, ahora=self.ahora)
        for i in range(2, LIMITE_PANEL + 3):
            agregar(i)
        with CaptureQueriesContext(connection) as muchas:
            datos_campana(funcionario, ahora=self.ahora)
        self.assertEqual(len(muchas), len(pocas))


class MarcarVistasTests(CampanaBase):
    def test_avanza_hasta_el_corte(self):
        funcionario = self._funcionario(vistas_hasta=self.ahora - 2 * UN_DIA)
        marcar_vistas(funcionario, corte=self.ahora - UN_DIA, ahora=self.ahora)
        self.assertEqual(self._marca(funcionario), self.ahora - UN_DIA)

    def test_nunca_retrocede(self):
        funcionario = self._funcionario(vistas_hasta=self.ahora - UN_DIA)
        marcar_vistas(funcionario, corte=self.ahora - 3 * UN_DIA, ahora=self.ahora)
        self.assertEqual(self._marca(funcionario), self.ahora - UN_DIA)

    def test_un_corte_futuro_se_limita_a_ahora(self):
        funcionario = self._funcionario(vistas_hasta=self.ahora - UN_DIA)
        marcar_vistas(funcionario, corte=self.ahora + UN_DIA, ahora=self.ahora)
        self.assertEqual(self._marca(funcionario), self.ahora)

    def test_sin_corte_usa_ahora(self):
        funcionario = self._funcionario(vistas_hasta=self.ahora - UN_DIA)
        marcar_vistas(funcionario, ahora=self.ahora)
        self.assertEqual(self._marca(funcionario), self.ahora)

    def test_solo_cambia_al_funcionario_indicado(self):
        uno = self._funcionario(1, vistas_hasta=self.ahora - 2 * UN_DIA)
        otro = self._funcionario(2, vistas_hasta=self.ahora - 2 * UN_DIA)
        marcar_vistas(uno, ahora=self.ahora)
        self.assertEqual(self._marca(otro), self.ahora - 2 * UN_DIA)

    def test_una_alerta_creada_despues_del_corte_sigue_siendo_nueva(self):
        funcionario = self._funcionario(vistas_hasta=self.ahora - UN_DIA)
        corte = self.ahora - UNA_HORA
        self._caso(creada=self.ahora - 2 * UNA_HORA, nombre="Vista")
        durante = self._caso(creada=self.ahora, nombre="Creada con la página abierta")
        marcar_vistas(funcionario, corte=corte, ahora=self.ahora)
        funcionario.refresh_from_db()
        datos = datos_campana(funcionario, ahora=self.ahora)
        self.assertEqual(datos["pendientes"], 1)
        self.assertEqual([a["id"] for a in datos["alertas"] if a["nueva"]], [durante.pk])

    def test_marcar_vistas_apaga_el_badge_pero_no_revisa_las_alertas(self):
        funcionario = self._funcionario(vistas_hasta=self.ahora - UN_DIA)
        alerta = self._caso(creada=self.ahora - UNA_HORA)
        self.assertEqual(datos_campana(funcionario, ahora=self.ahora)["pendientes"], 1)
        marcar_vistas(funcionario, corte=self.ahora, ahora=self.ahora)
        funcionario.refresh_from_db()
        datos = datos_campana(funcionario, ahora=self.ahora)
        self.assertEqual(datos["pendientes"], 0)
        self.assertFalse(datos["alertas"][0]["nueva"])
        alerta.refresh_from_db()
        self.assertFalse(alerta.revisada)  # "vista" no es "revisada"


class VistaMarcarVistasTests(CampanaBase):
    def setUp(self):
        super().setUp()
        self.funcionario = self._funcionario(1, vistas_hasta=self.ahora - 2 * UN_DIA)
        autenticar_funcionario(self.client, self.funcionario)
        self.url = reverse("campana_marcar_vistas")

    def _post(self, cuerpo):
        return self.client.post(self.url, data=cuerpo, content_type="application/json")

    def test_la_url_es_la_que_espera_el_frontend(self):
        self.assertEqual(self.url, "/alertas/campana/vistas/")

    def test_guarda_la_marca_y_responde_ok(self):
        corte = self.ahora - UNA_HORA
        respuesta = self._post(json.dumps({"corte": corte.isoformat()}))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {"ok": True})
        self.assertEqual(self._marca(self.funcionario), corte)

    def test_sin_cuerpo_usa_el_momento_de_la_peticion(self):
        respuesta = self._post("")
        self.assertEqual(respuesta.status_code, 200)
        self.assertGreater(self._marca(self.funcionario), self.ahora - UNA_HORA)

    def test_cuerpos_invalidos_dan_400_y_no_cambian_nada(self):
        marca = self._marca(self.funcionario)
        invalidos = [
            "{mal", "[]", '"texto"', "null", '{"corte": 123}', '{"corte": "ayer"}',
            '{"corte": "2026-12-12T06:00:00"}',            # sin zona horaria
            '{"corte": "2026-13-45T06:00:00+00:00"}',      # la fecha no existe
        ]
        for cuerpo in invalidos:
            with self.subTest(cuerpo=cuerpo):
                respuesta = self._post(cuerpo)
                self.assertEqual(respuesta.status_code, 400)
                self.assertEqual(respuesta.json(), {"ok": False, "error": "solicitud_invalida"})
                self.assertEqual(self._marca(self.funcionario), marca)

    def test_405_con_otros_metodos(self):
        for metodo in ("get", "put", "patch", "delete"):
            with self.subTest(metodo=metodo):
                respuesta = getattr(self.client, metodo)(self.url)
                self.assertEqual(respuesta.status_code, 405)
                self.assertEqual(respuesta.json(), {"ok": False, "error": "metodo_no_permitido"})
                self.assertEqual(respuesta["Allow"], "POST")

    def test_401_sin_funcionario(self):
        self.client.logout()
        respuesta = self._post("{}")
        self.assertEqual(respuesta.status_code, 401)
        self.assertEqual(respuesta.json(), {"ok": False, "error": "sin_funcionario"})

    def test_el_middleware_csrf_esta_activo(self):
        marca = self._marca(self.funcionario)
        cliente = Client(enforce_csrf_checks=True)
        self.assertEqual(cliente.post(self.url, data="{}", content_type="application/json").status_code, 403)
        self.assertEqual(self._marca(self.funcionario), marca)


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class CampanaEnLaPaginaTests(CampanaBase):
    """El tag {% campana_alertas %} del header con datos reales."""

    def _autenticar(self, funcionario):
        autenticar_funcionario(self.client, funcionario)

    def test_la_pagina_trae_la_url_del_aviso_el_corte_y_el_token(self):
        funcionario = self._funcionario(1, vistas_hasta=self.ahora - UN_DIA)
        self._autenticar(funcionario)
        self._caso(creada=self.ahora - UNA_HORA)
        respuesta = self.client.get("/alertas/")
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, f"urlVistas: '{reverse('campana_marcar_vistas')}'")
        self.assertContains(respuesta, "corte: '")
        self.assertContains(respuesta, "pendientes: 1")

    def test_el_corte_de_la_pagina_es_una_fecha_con_zona_horaria(self):
        funcionario = self._funcionario(1, vistas_hasta=self.ahora - UN_DIA)
        self._autenticar(funcionario)
        html = self.client.get("/alertas/").content.decode()
        corte = re.search(r"corte: '([^']+)'", html).group(1)
        self.assertTrue(campana_views.parse_datetime(corte) is not None)
        self.assertFalse(timezone.is_naive(campana_views.parse_datetime(corte)))

    def test_el_panel_dibuja_la_alerta_con_su_nivel_anterior(self):
        funcionario = self._funcionario(1, vistas_hasta=self.ahora - UN_DIA)
        self._autenticar(funcionario)
        alerta = self._caso(estado=self.grave, creada=self.ahora - UNA_HORA, nombre="Ana Pérez")
        self._historial(alerta.alumno, self.grave, self.leve, self.ahora - 2 * UNA_HORA)
        html = self.client.get("/alertas/").content.decode()
        self.assertIn("Ana Pérez", html)
        self.assertIn("Leve", html)

    def test_si_la_campana_falla_la_pagina_sigue_respondiendo(self):
        funcionario = self._funcionario(1)
        self._autenticar(funcionario)
        with mock.patch("alertas.templatetags.campana_alertas.datos_campana", side_effect=RuntimeError("falla")):
            with self.assertLogs("alertas.templatetags.campana_alertas", level="ERROR"):
                respuesta = self.client.get("/alertas/")
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "No se pudieron cargar las alertas")


class IndependenciaTests(TestCase):
    """Lo nuevo no importa de monitoreo ni de asistencia, ni nombra roles o estados."""

    def _codigos(self):
        return {
            "campana_queries": Path(campana_queries.__file__).read_text(encoding="utf-8"),
            "campana_service": Path(campana_service.__file__).read_text(encoding="utf-8"),
            "views/campana": Path(campana_views.__file__).read_text(encoding="utf-8"),
        }

    def test_no_importan_de_monitoreo_ni_asistencia(self):
        for modulo, codigo in self._codigos().items():
            for app in ("monitoreo", "asistencia"):
                with self.subTest(modulo=modulo, app=app):
                    self.assertIsNone(re.search(rf"^\s*(from|import)\s+{app}\b", codigo, re.MULTILINE))

    def test_no_nombran_roles_ni_estados(self):
        for modulo, codigo in self._codigos().items():
            for nombre in (
                "asistente social", "trabajadora social", "rector", "inspector", "profesor jefe",
                "óptimo", "adecuado", "atención", "crítico",
            ):
                with self.subTest(modulo=modulo, nombre=nombre):
                    self.assertNotIn(nombre, codigo.lower())
