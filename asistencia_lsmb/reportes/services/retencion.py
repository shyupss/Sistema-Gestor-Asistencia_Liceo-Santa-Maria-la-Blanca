from datetime import timedelta

from django.utils import timezone

from reportes.models import ReporteGenerado

DIAS_RETENCION_REPORTES = 365


def expirar_archivos_reportes():
    limite = timezone.now() - timedelta(days=DIAS_RETENCION_REPORTES)
    # Se borra el archivo, pero se conserva el registro como historial de reportes.
    reportes = (
        ReporteGenerado.objects.filter(creado_en__lt=limite)
        .exclude(archivo="")
        .iterator()
    )
    expirados = 0

    for reporte in reportes:
        reporte.archivo.delete(save=False)
        reporte.archivo = ""
        reporte.estado = "expirado"
        reporte.save(update_fields=["archivo", "estado", "actualizado_en"])
        expirados += 1

    return expirados
