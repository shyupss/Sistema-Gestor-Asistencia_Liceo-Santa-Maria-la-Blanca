"""Qué días cuentan como hábiles para el envío automático de correos (ALERTAS_ES_DIA_HABIL).

Vive en el proyecto, y no en la app de alertas, porque junta datos de otra app: los
feriados irrenunciables que ya conoce el registro de asistencia.
"""
from asistencia.services.feriados import FeriadosError, validar_dia_asistencia


def es_dia_habil(fecha):
    """Lunes a viernes que no sea un feriado irrenunciable."""
    if fecha.weekday() >= 5:
        return False
    try:
        validar_dia_asistencia(fecha)
    except FeriadosError:
        return False
    return True
