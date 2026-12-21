"""Cuándo toca enviar el resumen de alertas: función pura sobre ConfigGeneral.

No toca la base de datos ni envía nada. Las reglas son las de ConfigGeneral (siempre a
`hora_envio`, hora de Chile):
- diario: cada día hábil; si el día no es hábil, se salta (no se pospone).
- semanal: el día de la semana `dia_semana_envio`; si no es hábil, pasa al siguiente día hábil.
- mensual, según `mensual_tipo`:
  * dia_mes: el día del mes `dia_mes_envio`; si el mes no lo tiene, el último día del mes; y si
    ese día no es hábil, pasa al siguiente día hábil (que puede caer en el mes siguiente).
  * primer_habil: el primer día hábil del mes.
  * ultimo_habil: el último día hábil del mes, buscado hacia atrás desde el último día (no se
    pospone: por eso no se puede expresar con `dia_mes_envio`).

La ventana `periodo_envio_desde`/`periodo_envio_hasta` (vacía = sin límite) deja fuera los
envíos cuya fecha de envío, ya movida al día hábil, cae fuera de ella.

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


def _habil_del_mes(anio, mes, es_habil, desde_el_final):
    """El primer (o el último) día hábil de ese mes; None si el mes no tiene ninguno."""
    ultimo_dia = calendar.monthrange(anio, mes)[1]
    dias = range(ultimo_dia, 0, -1) if desde_el_final else range(1, ultimo_dia + 1)
    for dia in dias:
        fecha = datetime.date(anio, mes, dia)
        if es_habil(fecha):
            return fecha
    return None


def _fecha_mensual(config, anio, mes, es_habil):
    if config.mensual_tipo == ConfigGeneral.MENSUAL_PRIMER_HABIL:
        return _habil_del_mes(anio, mes, es_habil, desde_el_final=False)
    if config.mensual_tipo == ConfigGeneral.MENSUAL_ULTIMO_HABIL:
        return _habil_del_mes(anio, mes, es_habil, desde_el_final=True)
    if config.mensual_tipo == ConfigGeneral.MENSUAL_DIA_MES:
        ultimo_dia = calendar.monthrange(anio, mes)[1]
        return _siguiente_habil(datetime.date(anio, mes, min(config.dia_mes_envio, ultimo_dia)), es_habil)
    raise ValueError(f"Tipo de envío mensual desconocido: {config.mensual_tipo!r}.")


def _fechas_mensual(config, hoy, es_habil):
    anio, mes = hoy.year, hoy.month
    for _ in range(LIMITE_MESES_ATRAS):
        efectiva = _fecha_mensual(config, anio, mes, es_habil)
        if efectiva is not None:
            yield efectiva
        anio, mes = (anio - 1, 12) if mes == 1 else (anio, mes - 1)


def ultimo_envio_programado(config, ahora, es_habil=dia_de_semana):
    """El momento (con zona horaria) del último envío que le tocaba a `config`, a `ahora` o antes.

    Devuelve None si la configuración no está activa o si no hay ninguno (dentro de la
    ventana) en el último año o poco menos. `ahora` debe tener zona horaria. Las fechas
    candidatas salen de la más reciente a la más antigua, así que la primera que está en la
    ventana y ya pasó es el último envío.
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
    desde, hasta = config.periodo_envio_desde, config.periodo_envio_hasta
    for fecha in fechas:
        # Fuera de la ventana no se envía; se sigue mirando por si alguna otra fecha sí cae dentro.
        if (desde is not None and fecha < desde) or (hasta is not None and fecha > hasta):
            continue
        momento = datetime.datetime.combine(fecha, config.hora_envio, tzinfo=zona)
        if momento <= ahora:
            return momento
    return None
