"""Consultas de la campana del header: alertas recientes y cuántas son nuevas para un funcionario.

Reutilizan alertas_vigentes (misma regla de "vigente": matrícula activa, curso de esa matrícula, porcentaje) y
con_estado_anterior (el estado que tenía el alumno antes del de la alerta). Solo cambian el orden y el criterio de
"nueva". Reciben `periodo` como instancia o id y `cursos` como QuerySet o ids (None = todos), igual que
alertas_vigentes.
"""
from alertas.queries.alerta_queries import alertas_vigentes, con_estado_anterior

LIMITE_PANEL = 10  # el panel de la campana muestra las 10 alertas más recientes


def alertas_recientes(periodo, cursos=None, hoy=None):
    """Alertas vigentes (revisadas o no) de la más reciente a la más antigua: (fecha_creacion, pk) descendente.

    QuerySet sin cortar: quien lo use aplica el límite (`[:LIMITE_PANEL]`). Además de lo que anota alertas_vigentes
    (`curso_id`, `porcentaje_asistencia`) anota `estado_anterior_id` (None si no hay historial).
    """
    return con_estado_anterior(
        alertas_vigentes(periodo, cursos=cursos, hoy=hoy)
    ).order_by("-fecha_creacion", "-pk")


def alertas_nuevas(periodo, vistas_hasta, cursos=None, hoy=None):
    """Alertas vigentes sin revisar creadas después de `vistas_hasta`: son las que cuenta el badge.

    Una alerta que otro funcionario ya revisó no es una novedad. QuerySet: el badge es `.count()`.
    """
    return alertas_vigentes(
        periodo, cursos=cursos, solo_sin_revisar=True, hoy=hoy,
    ).filter(fecha_creacion__gt=vistas_hasta)
