"""Descarga de los archivos subidos (/media/…): exige sesión y respeta el alcance por curso.

Los certificados de las justificaciones y los reportes traen datos de alumnos, así que el proxy NO debe publicar la
carpeta media: los archivos se entregan solo por esta vista. Lo que no pertenece a un registro conocido, o está fuera
del alcance de la sesión, responde 404.
"""
from pathlib import PurePosixPath

from django.http import FileResponse, Http404
from django.utils import timezone
from django.views.decorators.http import require_safe

from alertas.queries.periodo_queries import periodo_actual
from alertas.services.alcance_sesion import alcance_o_denegar
from asistencia.models import Adjunto_Justificacion
from reportes.models import ReporteGenerado
from reportes.queries.reportes_query import obtener_periodos
from reportes.services.alcance_reportes import reportes_visibles

# Se abren en el navegador; el resto se descarga (un HTML o SVG subido no debe ejecutarse en nuestro dominio).
SE_ABREN_EN_EL_NAVEGADOR = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp"}


def _archivo_visible(alcance, ruta):
    """(archivo, nombre para mostrar) del registro dueño de la ruta, o 404."""
    adjunto = Adjunto_Justificacion.objects.select_related("justificacion__alumno").filter(archivo=ruta).first()
    if adjunto is not None:
        hoy = timezone.localdate()
        alcance.exigir_alumno(adjunto.justificacion.alumno, periodo_actual(hoy), hoy)
        return adjunto.archivo, adjunto.nombre_original
    if ReporteGenerado.objects.filter(archivo=ruta).exists():
        reporte = reportes_visibles(alcance, obtener_periodos()).filter(archivo=ruta).first()
        if reporte is not None:
            return reporte.archivo, PurePosixPath(ruta).name
    raise Http404("Archivo no encontrado.")


@require_safe
def descargar_archivo(request, ruta):
    archivo, nombre = _archivo_visible(alcance_o_denegar(request), ruta)
    try:
        contenido = archivo.open("rb")
    except FileNotFoundError as error:
        raise Http404("Archivo no encontrado.") from error
    respuesta = FileResponse(
        contenido,
        as_attachment=PurePosixPath(ruta).suffix.lower() not in SE_ABREN_EN_EL_NAVEGADOR,
        filename=nombre,
    )
    respuesta["Cache-Control"] = "private, no-store"
    return respuesta
