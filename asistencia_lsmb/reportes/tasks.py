from celery import shared_task

from reportes.services.retencion import expirar_archivos_reportes


@shared_task
def expirar_reportes_antiguos():
    return expirar_archivos_reportes()
