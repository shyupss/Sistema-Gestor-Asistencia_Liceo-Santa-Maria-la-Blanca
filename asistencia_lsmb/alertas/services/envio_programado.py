"""Envío automático de los resúmenes de alertas, según ConfigGeneral.

`ejecutar_envio_programado` la llama la tarea de Celery cada pocos minutos. Cada vez:
1. Calcula el último envío programado (programacion_envio). Si la configuración está
   inactiva, o ese momento pasó hace más de TOLERANCIA_ENVIO, no hace nada: tras una
   caída larga no se manda un resumen atrasado.
2. Toma ese momento en EnvioProgramado (una fila por momento, única): así cada envío
   se procesa una sola vez aunque la tarea corra muchas veces o a la vez.
3. Envía a cada destinatario con contenido que no tenga una Notificacion desde ese
   momento. Un envío manual real hecho después también cuenta como enviado.
4. Si alguno falló, deja el envío abierto y lo reintenta pasada ESPERA_REINTENTO, hasta
   MAX_INTENTOS intentos en total. Un envío interrumpido (la tarea murió a medias) se
   retoma igual, y solo a quienes faltan.

Los destinatarios y su contenido son los de resumen_alertas; el correo, el de envio_alertas.
Los fallos van al log, como en el envío manual.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from alertas.models import ConfigGeneral
from alertas.queries.destinatario_queries import funcionarios_con_permiso
from alertas.queries.envio_queries import (
    bloquear_envio,
    cerrar_envio,
    fue_notificado_desde,
    obtener_o_crear_envio,
    reclamar_reintento,
    registrar_resultado,
)
from alertas.services.alertas_service import PERMISO_REVISAR_ALERTAS
from alertas.services.envio_alertas import CANAL, ENVIADO, FALLIDO, SIN_CORREO, enviar_resumen
from alertas.services.programacion_envio import dia_de_semana, ultimo_envio_programado
from alertas.services.resumen_alertas import construir_resumenes

logger = logging.getLogger(__name__)

# Cuánto después de su hora todavía se envía un resumen que no salió a tiempo.
TOLERANCIA_ENVIO = timedelta(hours=6)
# Desde el último intento, cuánto se espera para reintentar (o retomar uno interrumpido).
ESPERA_REINTENTO = timedelta(minutes=30)
# Intentos en total por envío programado.
MAX_INTENTOS = 4

INACTIVO = "inactivo"
SIN_ENVIO_PENDIENTE = "sin_envio_pendiente"
YA_PROCESADO = "ya_procesado"
EN_CURSO = "en_curso"
PROCESADO = "procesado"
CON_FALLOS = "con_fallos"
ABANDONADO = "abandonado"


def dia_habil_configurado():
    """La función de día hábil de settings.ALERTAS_ES_DIA_HABIL (ruta con puntos); lunes a viernes si no hay."""
    ruta = (getattr(settings, "ALERTAS_ES_DIA_HABIL", "") or "").strip()
    return import_string(ruta) if ruta else dia_de_semana


def _resultado(estado, programado=None, envio=None, **conteos):
    """Resultado serializable a JSON (lo guarda Celery)."""
    resultado = {
        "estado": estado,
        "programado": programado.isoformat() if programado else None,
        "intento": envio.intentos if envio else 0,
    }
    resultado.update(conteos)
    return resultado


def ejecutar_envio_programado(ahora=None, es_habil=None):
    """Envía el resumen programado si toca y no se hizo; devuelve un dict con lo ocurrido.

    `ahora` y `es_habil` se pueden pasar para probar; por defecto, la hora actual y
    dia_habil_configurado().
    """
    ahora = ahora or timezone.now()
    config = ConfigGeneral.obtener()
    if not config.activa:
        return _resultado(INACTIVO)
    programado = ultimo_envio_programado(config, ahora, es_habil or dia_habil_configurado())
    if programado is None or ahora - programado > TOLERANCIA_ENVIO:
        return _resultado(SIN_ENVIO_PENDIENTE, programado)

    envio, creado = obtener_o_crear_envio(programado, ahora)
    if not creado:
        if envio.fin is not None:
            return _resultado(YA_PROCESADO, programado, envio)
        if ahora - envio.inicio < ESPERA_REINTENTO:
            return _resultado(EN_CURSO, programado, envio)
        if envio.intentos >= MAX_INTENTOS:
            cerrar_envio(envio.pk, ahora)
            logger.error(
                "El envío programado del %s se abandonó: quedó sin terminar tras %s intentos.",
                programado, envio.intentos,
            )
            return _resultado(ABANDONADO, programado, envio)
        if not reclamar_reintento(envio, ahora):
            return _resultado(EN_CURSO, programado, envio)
        envio.refresh_from_db()
    return _enviar(envio, programado, ahora)


def _enviar(envio, programado, ahora):
    funcionarios = sorted(funcionarios_con_permiso(PERMISO_REVISAR_ALERTAS), key=lambda f: f.pk)
    resumenes = construir_resumenes(funcionarios, timezone.localdate(ahora))
    enviados = fallidos = ya_notificados = sin_correo = 0
    for resumen in resumenes:
        # Un destinatario a la vez: otra ejecución del mismo envío espera aquí y, al
        # entrar, ve la Notificacion de esta y lo salta.
        with transaction.atomic():
            bloquear_envio(envio.pk)
            if fue_notificado_desde(resumen.funcionario.pk, programado, CANAL):
                ya_notificados += 1
                continue
            resultado = enviar_resumen(resumen, ahora=ahora)
        if resultado == ENVIADO:
            enviados += 1
        elif resultado == FALLIDO:
            fallidos += 1
        elif resultado == SIN_CORREO:
            sin_correo += 1

    abandonar = fallidos > 0 and envio.intentos >= MAX_INTENTOS
    registrar_resultado(envio.pk, enviados, fallidos, ahora if (fallidos == 0 or abandonar) else None)
    estado = PROCESADO if fallidos == 0 else (ABANDONADO if abandonar else CON_FALLOS)
    log = logger.error if abandonar else logger.info
    log(
        "Envío programado del %s (intento %s): %s enviados, %s fallidos, %s ya notificados, "
        "%s sin correo, %s sin contenido.",
        programado, envio.intentos, enviados, fallidos, ya_notificados, sin_correo,
        len(funcionarios) - len(resumenes),
    )
    return _resultado(
        estado, programado, envio,
        enviados=enviados, fallidos=fallidos, ya_notificados=ya_notificados,
        sin_correo=sin_correo, sin_contenido=len(funcionarios) - len(resumenes),
    )
