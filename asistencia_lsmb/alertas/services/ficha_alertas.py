"""Filas de la pestaña "Alertas" de las fichas del alumno y del curso.

Cada alerta se muestra con su situación real, que sale de tres datos del modelo:
  - pendiente: vigente (sin fecha de cierre) y sin revisar;
  - revisada: vigente y ya gestionada por un funcionario (con fecha y nota opcional);
  - cerrada: tiene fecha y motivo de cierre. Se cierra sola (ver alertas_service).

Una alerta cerrada pudo haberse revisado antes de cerrarse: la fila conserva esos datos.

`puede_revisar` indica si el funcionario recibido puede revisarla ahora, con la misma regla
del servicio de revisión (alertas_service.puede_revisar), para ofrecer el botón solo a
quien puede usarlo. Solo se calcula para las pendientes, y el permiso y el alcance del funcionario
se consultan una sola vez para todas las filas: las consultas no crecen con el historial.
"""
from alertas.services.alertas_service import puede_revisar

PENDIENTE = "pendiente"
REVISADA = "revisada"
CERRADA = "cerrada"


def _situacion(alerta):
    if alerta.fecha_cierre is not None:
        return CERRADA
    return REVISADA if alerta.revisada else PENDIENTE


def filas_alertas(alertas, funcionario=None, ahora=None):
    """Una fila (dict) por alerta del queryset `alertas`, en el mismo orden.

    Claves: id, estado (nombre), fecha_creacion, situacion (PENDIENTE, REVISADA o CERRADA),
    vigente, fecha_cierre, motivo_cierre (texto legible o None), revisada, revisada_por
    (nombre o None), fecha_revision, nota ("" si no hay), puede_revisar, alumno_id y alumno_nombre.
    `funcionario` es quien mira la ficha (None si no se sabe quién es: nadie puede revisar).
    Hace una sola consulta para las alertas, su estado, el alumno y quien las revisó.
    """
    filas = []
    memo = {}  # permiso y alcance del funcionario, que no cambian de una alerta a otra
    for alerta in alertas.select_related("estado", "alumno", "funcionario_revisa"):
        situacion = _situacion(alerta)
        filas.append({
            "id": alerta.pk,
            "estado": alerta.estado.nombre,
            "fecha_creacion": alerta.fecha_creacion,
            "situacion": situacion,
            "vigente": alerta.fecha_cierre is None,
            "fecha_cierre": alerta.fecha_cierre,
            "motivo_cierre": alerta.get_motivo_cierre_display() if alerta.motivo_cierre else None,
            "revisada": alerta.revisada,
            "revisada_por": alerta.funcionario_revisa.nombre if alerta.funcionario_revisa_id else None,
            "fecha_revision": alerta.fecha_revision,
            "nota": alerta.nota or "",
            "puede_revisar": situacion == PENDIENTE and puede_revisar(alerta, funcionario, ahora, memo),
            "alumno_id": alerta.alumno_id,
            "alumno_nombre": alerta.alumno.nombre,
        })
    return filas
