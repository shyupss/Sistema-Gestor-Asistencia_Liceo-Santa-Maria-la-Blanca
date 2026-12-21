"""Tareas programadas de alertas (Celery beat: CELERY_BEAT_SCHEDULE en settings.py)."""
from celery import shared_task

from alertas.services.alertas_service import barrido_cierres, reconciliar_alertas
from alertas.services.envio_programado import ejecutar_envio_programado


@shared_task
def enviar_resumenes_programados():
    """Envía los resúmenes de alertas si, según ConfigGeneral, ya toca y aún no se hizo."""
    return ejecutar_envio_programado()


@shared_task
def mantener_alertas():
    """Cierra las alertas de períodos terminados o de alumnos sin matrícula y reconcilia el resto.

    Una vez al día, antes del horario de envío, para que los resúmenes salgan al día.
    """
    cierres = barrido_cierres()
    reconciliacion = reconciliar_alertas()
    return {"cierres": cierres, "reconciliacion": reconciliacion}
