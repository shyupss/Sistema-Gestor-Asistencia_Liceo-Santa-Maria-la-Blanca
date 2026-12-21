"""Alertas armadas para mostrar: los datos que consumen las tarjetas del listado y la campana.

`tarjetas_alerta` convierte alertas ya consultadas en diccionarios, para que las
plantillas no toquen el ORM. Cada alerta debe venir de alertas_vigentes (que anota
`curso_id` y `porcentaje_asistencia` y carga `alumno` y `estado`) y de
con_estado_anterior (que anota `estado_anterior_id`). Hace dos consultas fijas
(estados y cursos), sin importar cuántas alertas reciba.

Cada diccionario lleva:

    id              int
    alumno          {"id": int, "nombre": str, "rut": str}
    curso           {"nivel_romano": "IV", "grupo": "B"}
    nivel           {"id": int, "nombre": str, "color": "rojo", "clases": {...}}  (el Estado de la alerta; color =
                    Estado.color; clases = clases_tarjeta(color), resuelve también el gris)
    nivel_anterior  str | None  (nombre del estado anterior del alumno; None si no hay)
    porcentaje      str   "72%", "72,5%" o "sin datos"
    mensaje         str   "La asistencia es 72%, por debajo del 75%."
    fecha           date  (día local de creación de la alerta)
    fecha_creacion  datetime  (instante de creación)
    revisada        bool

El "75%" del mensaje es el umbral_minimo del estado inmediatamente mejor al de la
alerta; si no hay uno mejor, el mensaje no lo lleva.
"""
from django.utils import timezone

from academico.models import Curso
from alertas.models import Estado
from alertas.services.colores_nivel import clases_tarjeta
from alertas.services.formato import formatear_porcentaje_corto


def _umbral_siguiente(estados):
    """{estado_id: umbral_minimo del estado inmediatamente mejor} (None si no hay uno mejor)."""
    umbrales = sorted({estado.umbral_minimo for estado in estados})
    siguiente = {}
    for estado in estados:
        mejores = [umbral for umbral in umbrales if umbral > estado.umbral_minimo]
        siguiente[estado.pk] = mejores[0] if mejores else None
    return siguiente


def _mensaje(porcentaje, umbral):
    if porcentaje is None:
        return "Sin datos de asistencia."
    texto = formatear_porcentaje_corto(porcentaje)
    if umbral is None:
        return f"La asistencia es {texto}."
    return f"La asistencia es {texto}, por debajo del {formatear_porcentaje_corto(umbral)}."


def tarjetas_alerta(alertas):
    """Lista de diccionarios (ver el docstring del módulo), en el mismo orden que `alertas`."""
    alertas = list(alertas)
    if not alertas:
        return []
    estados = list(Estado.objects.all())
    nombre_de = {estado.pk: estado.nombre for estado in estados}
    umbral_siguiente = _umbral_siguiente(estados)
    cursos = Curso.objects.in_bulk({alerta.curso_id for alerta in alertas})
    resultado = []
    for alerta in alertas:
        curso = cursos[alerta.curso_id]
        resultado.append({
            "id": alerta.pk,
            "alumno": {"id": alerta.alumno_id, "nombre": alerta.alumno.nombre, "rut": alerta.alumno.rut},
            "curso": {"nivel_romano": curso.nivel_romano, "grupo": curso.grupo},
            "nivel": {
                "id": alerta.estado_id, "nombre": alerta.estado.nombre, "color": alerta.estado.color,
                "clases": clases_tarjeta(alerta.estado.color),
            },
            "nivel_anterior": nombre_de.get(alerta.estado_anterior_id),
            "porcentaje": formatear_porcentaje_corto(alerta.porcentaje_asistencia),
            "mensaje": _mensaje(alerta.porcentaje_asistencia, umbral_siguiente[alerta.estado_id]),
            "fecha": timezone.localtime(alerta.fecha_creacion).date(),
            "fecha_creacion": alerta.fecha_creacion,
            "revisada": alerta.revisada,
        })
    return resultado
