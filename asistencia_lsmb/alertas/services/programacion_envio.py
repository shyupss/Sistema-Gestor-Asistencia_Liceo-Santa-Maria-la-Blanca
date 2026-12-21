"""Cuándo toca enviar el resumen de alertas: función pura sobre ConfigGeneral.

No toca la base de datos ni envía nada. Las reglas son las de ConfigGeneral (siempre a
`hora_envio`, hora de Chile):
- diario: cada día hábil; si el día no es hábil, se salta (no se pospone).
- semanal: el día de la semana `dia_semana_envio`; si no es hábil, pasa al siguiente día hábil.
- mensual: el día del mes `dia_mes_envio`; si el mes no lo tiene, el último día del mes; y si
  ese día no es hábil, pasa al siguiente día hábil (que puede caer en el mes siguiente).

Qué es un día hábil lo decide quien llama (`es_habil`); sin él, lunes a viernes.
"""
import calendar
import datetime

from django.utils import timezone

from alertas.models import ConfigGeneral

# Hasta dónde se busca hacia atrás o hacia adelante; con cualquier calendario real sobra.
LIMITE_DIAS_ATRAS = 62
LIMITE_SEMANAS_ATRAS = 10
LIMITE_MESES_ATRAS = 14
LIMITE_DIAS_HASTA_HABIL = 31


def dia_de_semana(fecha):
    """Día hábil por omisión: de lunes a viernes, sin considerar feriados."""
    return fecha.weekday() < 5


def _siguiente_habil(fecha, es_habil):
    """`fecha` si es hábil; si no, el primer día hábil posterior. None si no hay en un mes."""
    for dias in range(LIMITE_DIAS_HASTA_HABIL):
        candidata = fecha + datetime.timedelta(days=dias)
        if es_habil(candidata):
            return candidata
    return None


def _fechas_diario(hoy, es_habil):
    for dias in range(LIMITE_DIAS_ATRAS):
        fecha = hoy - datetime.timedelta(days=dias)
        if es_habil(fecha):
            yield fecha


def _fechas_semanal(config, hoy, es_habil):
    lunes = hoy - datetime.timedelta(days=hoy.weekday())
    for semanas in range(LIMITE_SEMANAS_ATRAS):
        base = lunes - datetime.timedelta(weeks=semanas) + datetime.timedelta(days=config.dia_semana_envio - 1)
        efectiva = _siguiente_habil(base, es_habil)
        if efectiva is not None:
            yield efectiva


def _fechas_mensual(config, hoy, es_habil):
    anio, mes = hoy.year, hoy.month
    for _ in range(LIMITE_MESES_ATRAS):
        ultimo_dia = calendar.monthrange(anio, mes)[1]
        base = datetime.date(anio, mes, min(config.dia_mes_envio, ultimo_dia))
        efectiva = _siguiente_habil(base, es_habil)
        if efectiva is not None:
            yield efectiva
        anio, mes = (anio - 1, 12) if mes == 1 else (anio, mes - 1)


def ultimo_envio_programado(config, ahora, es_habil=dia_de_semana):
    """El momento (con zona horaria) del último envío que le tocaba a `config`, a `ahora` o antes.

    Devuelve None si la configuración no está activa o si no hay ninguno en el último año
    o poco menos. `ahora` debe tener zona horaria. Las fechas candidatas salen de la más
    reciente a la más antigua, así que la primera que ya pasó es el último envío.
    """
    if timezone.is_naive(ahora):
        raise ValueError("`ahora` debe tener zona horaria.")
    if not config.activa:
        return None
    zona = timezone.get_default_timezone()
    hoy = ahora.astimezone(zona).date()
    if config.modo == ConfigGeneral.MODO_DIARIO:
        fechas = _fechas_diario(hoy, es_habil)
    elif config.modo == ConfigGeneral.MODO_SEMANAL:
        fechas = _fechas_semanal(config, hoy, es_habil)
    elif config.modo == ConfigGeneral.MODO_MENSUAL:
        fechas = _fechas_mensual(config, hoy, es_habil)
    else:
        raise ValueError(f"Modo de envío desconocido: {config.modo!r}.")
    for fecha in fechas:
        momento = datetime.datetime.combine(fecha, config.hora_envio, tzinfo=zona)
        if momento <= ahora:
            return momento
    return None
