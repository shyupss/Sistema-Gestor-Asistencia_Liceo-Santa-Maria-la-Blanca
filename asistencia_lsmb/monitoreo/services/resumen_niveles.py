"""Conteo de alumnos en alerta por nivel, para la tarjeta "Alertas por nivel" de /monitoreo."""
from collections import Counter

from alertas.models import Estado
from monitoreo.services.niveles import nivel_alerta, umbral_critico


def _porcentaje(parte, total):
    return round(parte * 100 / total) if total else 0


def resumen_alertas_por_nivel(estados_alumnos):
    """Resumen de los alumnos cuyo estado actual emite alerta.

    `niveles` trae todos los niveles que emiten alerta, tengan o no alumnos, del umbral más alto
    al más bajo: [{id, nombre, color, cantidad, porcentaje}].
    `atencion` y `critico` son las claves anteriores a los niveles configurables
    (crítico = el nivel emisor de menor umbral; atención = el resto).
    """
    en_alerta = [e for e in estados_alumnos if e.estado and e.estado.es_no_ideal]
    total = len(en_alerta)
    cantidades = Counter(e.estado_id for e in en_alerta)
    umbral = umbral_critico()
    critico = sum(nivel_alerta(e.estado, umbral) == "critico" for e in en_alerta)
    atencion = total - critico

    return {
        "niveles": [
            {
                "id": nivel.pk,
                "nombre": nivel.nombre,
                "color": nivel.color,
                "cantidad": cantidades[nivel.pk],
                "porcentaje": _porcentaje(cantidades[nivel.pk], total),
            }
            for nivel in Estado.objects.filter(es_no_ideal=True).order_by("-umbral_minimo")
        ],
        "total": total,
        "atencion": atencion,
        "critico": critico,
        "pct_atencion": _porcentaje(atencion, total),
        "pct_critico": _porcentaje(critico, total),
    }