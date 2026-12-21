"""Envío automático: ejecutar_envio_programado, las tareas de Celery y su programación (beat).

El cálculo de cuándo toca enviar se prueba aparte (test_programacion_envio); aquí se fija el
momento programado y se prueba qué se hace con él.
"""
import datetime
import json
import logging
from unittest import mock

from django.conf import settings
from django.core import mail
from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from alertas.models import ConfigGeneral, EnvioProgramado, Notificacion
from alertas.services import envio_programado as programado
from alertas.services import programacion_envio
from alertas.services.programacion_envio import dia_de_semana
from alertas.test_envio_alertas import BackendQueFalla, EnvioBase

MINUTO = datetime.timedelta(minutes=1)
FALLA = "alertas.test_envio_alertas.BackendQueFalla"


def siempre_habil(fecha):
    return True


class ProgramadoBase(EnvioBase):
    """Ana recibe un correo; Otro no tiene contenido. El momento programado fue hace un minuto."""

    def setUp(self):
        super().setUp()
        self.ahora = timezone.now().replace(microsecond=0)
        self.momento = self.ahora - MINUTO
        parche = mock.patch.object(programado, "ultimo_envio_programado", return_value=self.momento)
        self.ultimo = parche.start()
        self.addCleanup(parche.stop)

    def _correr(self, minutos=0):
        return programado.ejecutar_envio_programado(
            ahora=self.ahora + datetime.timedelta(minutes=minutos), es_habil=siempre_habil,
        )

    def _envio(self):
        return EnvioProgramado.objects.get()


class EnvioNormalTests(ProgramadoBase):
    def test_envia_a_quien_tiene_contenido_y_deja_el_registro(self):
        resultado = self._correr()
        self.assertEqual(resultado["estado"], programado.PROCESADO)
        self.assertEqual(
            (resultado["enviados"], resultado["fallidos"], resultado["sin_contenido"], resultado["ya_notificados"]),
            (1, 0, 1, 0),
        )
        self.assertEqual([m.to for m in mail.outbox], [[self.ana.email]])
        envio = self._envio()
        self.assertEqual(envio.fecha_programada, self.momento)
        self.assertEqual((envio.intentos, envio.enviados, envio.fallidos), (1, 1, 0))
        self.assertEqual(envio.fin, self.ahora)
        notificacion = Notificacion.objects.get()
        self.assertEqual((notificacion.funcionario, notificacion.fecha_envio), (self.ana, self.ahora))

    def test_el_resultado_se_puede_guardar_como_json(self):
        resultado = self._correr()
        self.assertEqual(json.loads(json.dumps(resultado)), resultado)
        self.assertEqual(resultado["programado"], self.momento.isoformat())

    def test_una_segunda_ejecucion_no_repite_el_envio(self):
        self._correr()
        resultado = self._correr(5)
        self.assertEqual(resultado["estado"], programado.YA_PROCESADO)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(EnvioProgramado.objects.count(), 1)

    def test_quien_recibio_un_envio_real_desde_el_momento_programado_no_recibe_otro(self):
        Notificacion.objects.create(funcionario=self.ana, canal="email", fecha_envio=self.momento + MINUTO / 2)
        resultado = self._correr()
        self.assertEqual((resultado["enviados"], resultado["ya_notificados"]), (0, 1))
        self.assertEqual(mail.outbox, [])
        self.assertIsNotNone(self._envio().fin)

    def test_un_envio_anterior_al_momento_programado_no_cuenta(self):
        Notificacion.objects.create(funcionario=self.ana, canal="email", fecha_envio=self.momento - MINUTO)
        self.assertEqual(self._correr()["enviados"], 1)

    def test_otro_canal_no_cuenta(self):
        Notificacion.objects.create(funcionario=self.ana, canal="sms", fecha_envio=self.momento + MINUTO / 2)
        self.assertEqual(self._correr()["enviados"], 1)

    def test_el_correo_sale_con_la_redireccion_de_pruebas_y_se_registra_igual(self):
        with self.settings(NOTIFICACIONES_DESTINO_PRUEBA="yo@example.cl"):
            self._correr()
        self.assertEqual(mail.outbox[0].to, ["yo@example.cl"])
        self.assertEqual(Notificacion.objects.filter(funcionario=self.ana).count(), 1)


class CuandoNoTocaTests(ProgramadoBase):
    def test_configuracion_inactiva(self):
        ConfigGeneral.objects.update_or_create(pk=1, defaults={"activa": False})
        resultado = self._correr()
        self.assertEqual(resultado["estado"], programado.INACTIVO)
        self.assertEqual((EnvioProgramado.objects.count(), mail.outbox), (0, []))

    def test_sin_momento_programado(self):
        self.ultimo.return_value = None
        self.assertEqual(self._correr()["estado"], programado.SIN_ENVIO_PENDIENTE)
        self.assertEqual((EnvioProgramado.objects.count(), mail.outbox), (0, []))

    def test_pasada_la_tolerancia_no_se_envia_un_resumen_atrasado(self):
        self.ultimo.return_value = self.ahora - programado.TOLERANCIA_ENVIO - MINUTO
        self.assertEqual(self._correr()["estado"], programado.SIN_ENVIO_PENDIENTE)
        self.assertEqual((EnvioProgramado.objects.count(), mail.outbox), (0, []))

    def test_dentro_de_la_tolerancia_se_envia_con_retraso(self):
        self.ultimo.return_value = self.ahora - programado.TOLERANCIA_ENVIO + MINUTO
        self.assertEqual(self._correr()["estado"], programado.PROCESADO)
        self.assertEqual(len(mail.outbox), 1)

    def test_con_la_configuracion_real_toma_el_momento_que_calcula(self):
        self.ultimo.side_effect = None
        parche = mock.patch.object(programado, "ultimo_envio_programado", wraps=programado.ultimo_envio_programado)
        parche.start()
        self.addCleanup(parche.stop)
        hora = (timezone.localtime(self.ahora) - MINUTO).time()
        ConfigGeneral.objects.update_or_create(
            pk=1, defaults={"activa": True, "modo": ConfigGeneral.MODO_DIARIO, "hora_envio": hora},
        )
        resultado = self._correr()
        self.assertEqual(resultado["estado"], programado.PROCESADO)
        self.assertEqual(self._envio().fecha_programada, self.momento)


class VentanaDeEnvioTests(ProgramadoBase):
    """Con la configuración real: un envío cuya fecha cae fuera de la ventana no se manda."""

    def setUp(self):
        super().setUp()
        # La base fija el momento programado con un mock; aquí se necesita el cálculo real, con la ventana.
        parche = mock.patch.object(programado, "ultimo_envio_programado", programacion_envio.ultimo_envio_programado)
        parche.start()
        self.addCleanup(parche.stop)
        self.fecha = timezone.localtime(self.momento).date()
        self.dia = datetime.timedelta(days=1)

    def _configurar(self, desde=None, hasta=None):
        ConfigGeneral.objects.update_or_create(pk=1, defaults={
            "activa": True, "modo": ConfigGeneral.MODO_DIARIO, "hora_envio": timezone.localtime(self.momento).time(),
            "periodo_envio_desde": desde, "periodo_envio_hasta": hasta,
        })

    def _assert_no_envia(self):
        self.assertEqual(self._correr()["estado"], programado.SIN_ENVIO_PENDIENTE)
        self.assertEqual((EnvioProgramado.objects.count(), mail.outbox), (0, []))

    def test_sin_ventana_se_envia(self):
        self._configurar()
        self.assertEqual(self._correr()["estado"], programado.PROCESADO)

    def test_dentro_de_la_ventana_se_envia(self):
        self._configurar(desde=self.fecha - self.dia, hasta=self.fecha + self.dia)
        self.assertEqual(self._correr()["estado"], programado.PROCESADO)
        self.assertEqual(len(mail.outbox), 1)

    def test_los_limites_cuentan_como_dentro(self):
        self._configurar(desde=self.fecha, hasta=self.fecha)
        self.assertEqual(self._correr()["estado"], programado.PROCESADO)

    def test_antes_de_que_empiece_la_ventana_no_se_envia(self):
        self._configurar(desde=self.fecha + self.dia)
        self._assert_no_envia()

    def test_despues_de_que_termina_la_ventana_no_se_envia(self):
        self._configurar(hasta=self.fecha - self.dia)
        self._assert_no_envia()


class FallosYReintentosTests(ProgramadoBase):
    def setUp(self):
        super().setUp()
        self.tercero = self._funcionario(self._rol("Rol general 2", recibe_todos=True), nombre="Tercero")
        override = override_settings(EMAIL_BACKEND=FALLA)
        override.enable()
        self.addCleanup(override.disable)
        # Los fallos son simulados: sus trazas en el log solo ensucian la salida de los tests.
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def test_un_fallo_deja_el_envio_abierto_y_los_demas_igual_reciben(self):
        BackendQueFalla.fallan = {self.ana.email}
        resultado = self._correr()
        self.assertEqual(resultado["estado"], programado.CON_FALLOS)
        self.assertEqual((resultado["enviados"], resultado["fallidos"]), (1, 1))
        self.assertEqual([m.to for m in mail.outbox], [[self.tercero.email]])
        envio = self._envio()
        self.assertIsNone(envio.fin)
        self.assertEqual((envio.intentos, envio.enviados, envio.fallidos), (1, 1, 1))

    def test_no_se_reintenta_antes_de_la_espera_y_despues_solo_a_quien_falto(self):
        BackendQueFalla.fallan = {self.ana.email}
        self._correr()
        BackendQueFalla.fallan = set()
        espera = programado.ESPERA_REINTENTO
        self.assertEqual(self._correr(minutos=5)["estado"], programado.EN_CURSO)
        self.assertEqual(len(mail.outbox), 1)

        resultado = self._correr(minutos=espera.total_seconds() // 60 + 1)
        self.assertEqual(resultado["estado"], programado.PROCESADO)
        self.assertEqual((resultado["enviados"], resultado["ya_notificados"], resultado["intento"]), (1, 1, 2))
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), sorted([self.tercero.email, self.ana.email]))
        envio = self._envio()
        self.assertIsNotNone(envio.fin)
        self.assertEqual((envio.intentos, envio.enviados, envio.fallidos), (2, 2, 0))

    def test_tras_el_maximo_de_intentos_se_abandona(self):
        BackendQueFalla.fallan = {self.ana.email, self.tercero.email}
        pasos = int(programado.ESPERA_REINTENTO.total_seconds() // 60) + 1
        estados = [self._correr(minutos=pasos * n)["estado"] for n in range(programado.MAX_INTENTOS)]
        self.assertEqual(estados, [programado.CON_FALLOS] * (programado.MAX_INTENTOS - 1) + [programado.ABANDONADO])
        envio = self._envio()
        self.assertIsNotNone(envio.fin)
        self.assertEqual((envio.intentos, envio.enviados, envio.fallidos), (programado.MAX_INTENTOS, 0, 2))
        BackendQueFalla.fallan = set()
        self.assertEqual(self._correr(minutos=pasos * programado.MAX_INTENTOS)["estado"], programado.YA_PROCESADO)
        self.assertEqual((mail.outbox, Notificacion.objects.count()), ([], 0))


class EnvioInterrumpidoTests(ProgramadoBase):
    def _abierto(self, hace, intentos=1):
        return EnvioProgramado.objects.create(
            fecha_programada=self.momento, inicio=self.ahora - hace, intentos=intentos,
        )

    def test_uno_interrumpido_se_retoma_pasada_la_espera(self):
        self._abierto(programado.ESPERA_REINTENTO + MINUTO)
        resultado = self._correr()
        self.assertEqual((resultado["estado"], resultado["intento"]), (programado.PROCESADO, 2))
        self.assertEqual(len(mail.outbox), 1)

    def test_uno_en_curso_no_se_toma_dos_veces(self):
        self._abierto(5 * MINUTO)
        resultado = self._correr()
        self.assertEqual(resultado["estado"], programado.EN_CURSO)
        self.assertEqual((mail.outbox, self._envio().intentos), ([], 1))

    def test_interrumpido_en_el_ultimo_intento_se_cierra_sin_enviar(self):
        self._abierto(programado.ESPERA_REINTENTO + MINUTO, intentos=programado.MAX_INTENTOS)
        with self.assertLogs(programado.logger, "ERROR"):
            resultado = self._correr()
        self.assertEqual(resultado["estado"], programado.ABANDONADO)
        self.assertEqual((mail.outbox, self._envio().fin), ([], self.ahora))

    def test_reclamar_el_reintento_lo_gana_uno_solo(self):
        from alertas.queries.envio_queries import reclamar_reintento
        envio = self._abierto(programado.ESPERA_REINTENTO + MINUTO)
        copia = EnvioProgramado.objects.get(pk=envio.pk)
        self.assertTrue(reclamar_reintento(envio, self.ahora))
        self.assertFalse(reclamar_reintento(copia, self.ahora))
        self.assertEqual(EnvioProgramado.objects.get().intentos, 2)


class CalendarioTests(SimpleTestCase):
    def test_usa_la_funcion_de_settings(self):
        with override_settings(ALERTAS_ES_DIA_HABIL="alertas.test_envio_programado.siempre_habil"):
            self.assertIs(programado.dia_habil_configurado(), siempre_habil)

    def test_sin_configurar_son_de_lunes_a_viernes(self):
        with override_settings(ALERTAS_ES_DIA_HABIL=""):
            self.assertIs(programado.dia_habil_configurado(), dia_de_semana)


class TareasTests(SimpleTestCase):
    def test_enviar_resumenes_programados_delega(self):
        from alertas import tasks
        with mock.patch.object(tasks, "ejecutar_envio_programado", return_value={"estado": "inactivo"}) as ejecutar:
            self.assertEqual(tasks.enviar_resumenes_programados(), {"estado": "inactivo"})
        ejecutar.assert_called_once_with()

    def test_mantener_alertas_cierra_y_luego_reconcilia(self):
        from alertas import tasks
        llamadas = []
        with mock.patch.object(tasks, "barrido_cierres", side_effect=lambda: llamadas.append("cierres") or {"fin_periodo": 1}), \
                mock.patch.object(tasks, "reconciliar_alertas", side_effect=lambda: llamadas.append("reconciliar") or {"creada": 2}):
            resultado = tasks.mantener_alertas()
        self.assertEqual(llamadas, ["cierres", "reconciliar"])
        self.assertEqual(resultado, {"cierres": {"fin_periodo": 1}, "reconciliacion": {"creada": 2}})

    def test_cada_entrada_de_beat_apunta_a_una_tarea_que_existe(self):
        from alertas import tasks
        from reportes import tasks as tareas_reportes
        existentes = {
            tasks.enviar_resumenes_programados.name, tasks.mantener_alertas.name,
            tareas_reportes.expirar_reportes_antiguos.name,
        }
        programadas = {entrada["task"] for entrada in settings.CELERY_BEAT_SCHEDULE.values()}
        self.assertEqual(programadas, existentes)

    def test_el_envio_se_revisa_cada_pocos_minutos_y_en_hora_de_chile(self):
        entrada = settings.CELERY_BEAT_SCHEDULE["enviar-resumenes-de-alertas"]
        self.assertLessEqual(entrada["schedule"], 10 * 60)
        self.assertLess(entrada["options"]["expires"], entrada["schedule"])
        self.assertEqual(settings.CELERY_TIMEZONE, settings.TIME_ZONE)
