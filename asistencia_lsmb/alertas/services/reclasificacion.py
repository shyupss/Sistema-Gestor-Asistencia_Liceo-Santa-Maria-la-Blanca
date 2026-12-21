"""Reclasificación de los alumnos cuando cambian los niveles (H15).

EstadoAlumno guarda el nivel que le tocó a cada alumno con los umbrales de ese momento. Al cambiar un umbral, agregar
un nivel o cambiar si un nivel emite alerta, lo guardado deja de ser correcto. Aquí se vuelve a clasificar a cada
alumno con el porcentaje que ya tiene guardado (no se recalcula la asistencia) y se deja el cambio en el historial.

Qué pasa con las alertas lo decide sincronizar_alerta (alertas_service): la reclasificación solo mueve de nivel; las
alertas se ajustan después con reconciliar_alertas.
"""
from django.db import transaction
from django.utils import timezone

from alertas.models import Estado, EstadoAlumno, HistorialEstadoAlumno
from alertas.services.niveles import clasificar_asistencia


def reclasificar_alumnos(ahora=None):
    """Mueve de nivel a los alumnos cuyo porcentaje ya no corresponde al nivel guardado.

    Solo mira los períodos que no han terminado (fecha_fin >= hoy): el de un período cerrado queda como estaba.
    Por cada alumno que cambia actualiza EstadoAlumno y agrega una fila a HistorialEstadoAlumno (con el nivel
    anterior). Idempotente. `ahora` (por defecto timezone.now()) define "hoy". Devuelve cuántos alumnos cambiaron.
    """
    ahora = ahora or timezone.now()
    hoy = timezone.localdate(ahora)
    estados = list(Estado.objects.all())
    if not estados:
        return 0
    cambiados = 0
    with transaction.atomic():
        # Se materializa la lista: no se escribe mientras se recorre un cursor sobre la misma tabla.
        vigentes = list(
            EstadoAlumno.objects.filter(periodo__fecha_fin__gte=hoy).select_related("estado").order_by("pk")
        )
        for estado_alumno in vigentes:
            nuevo = clasificar_asistencia(estado_alumno.porcentaje_asistencia, estados)
            if nuevo is None or nuevo.pk == estado_alumno.estado_id:
                continue
            HistorialEstadoAlumno.objects.create(
                alumno_id=estado_alumno.alumno_id,
                periodo_id=estado_alumno.periodo_id,
                estado_nuevo=nuevo,
                estado_anterior=estado_alumno.estado,
            )
            estado_alumno.estado = nuevo
            estado_alumno.save(update_fields=["estado", "ultima_actualizacion"])
            cambiados += 1
    return cambiados
