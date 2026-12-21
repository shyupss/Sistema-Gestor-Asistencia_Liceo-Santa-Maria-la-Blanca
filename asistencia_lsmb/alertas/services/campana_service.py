"""Campana del header: arma los datos del badge y del panel, y guarda cuándo el funcionario vio las alertas.

Qué es "nueva": una alerta vigente, sin revisar, creada después de `Funcionario.alertas_vistas_hasta`. "Vista" no es
"revisada": revisar (Alerta.revisada, marcar_revisada) es la gestión formal de la alerta y aquí no se toca.
Las alertas que muestra el panel salen de tarjetas_alerta, el mismo adaptador del listado.
"""
from django.utils import timezone

from alertas.models import Funcionario
from alertas.queries.alcance_queries import cursos_en_alcance
from alertas.queries.campana_queries import LIMITE_PANEL, alertas_nuevas, alertas_recientes
from alertas.queries.periodo_queries import periodo_actual
from alertas.services.tarjetas_alerta import tarjetas_alerta


def _alerta_del_panel(tarjeta, vistas_hasta):
    """La tarjeta del listado reducida al contrato del panel, más `nueva`."""
    return {
        "id": tarjeta["id"],
        "nueva": not tarjeta["revisada"] and tarjeta["fecha_creacion"] > vistas_hasta,
        "alumno": tarjeta["alumno"],
        "curso": tarjeta["curso"],
        "nivel": {"nombre": tarjeta["nivel"]["nombre"], "color": tarjeta["nivel"]["color"]},
        "nivel_anterior": tarjeta["nivel_anterior"],
        "porcentaje": tarjeta["porcentaje"],
        "fecha": tarjeta["fecha"],
    }


def datos_campana(funcionario, ahora=None):
    """Datos de la campana para `funcionario` (None = sin identificar). Fija: no crece con la cantidad de alertas.

    Devuelve {"pendientes": int, "corte": datetime, "alertas": [dict, ...]}:
    - pendientes: alertas nuevas (TODAS, no solo las del panel); es el número del badge.
    - corte: el instante en que se armaron los datos. El frontend lo devuelve a marcar_vistas, así una alerta creada
      mientras la página seguía abierta no se da por vista sin haberse mostrado.
    - alertas: hasta LIMITE_PANEL, de la más reciente a la más antigua, cada una con el contrato del tag
      campana_alertas (alertas/templatetags/campana_alertas.py).
    Alcance: con funcionario, solo los cursos de cursos_en_alcance (sin acceso no ve nada). Sin funcionario ve todas
    las alertas, pero ninguna es nueva: no hay a quién guardarle lo que ya vio.
    """
    ahora = ahora or timezone.now()
    hoy = timezone.localdate(ahora)
    periodo = periodo_actual(hoy)
    if periodo is None:
        return {"pendientes": 0, "corte": ahora, "alertas": []}

    if funcionario is None:
        cursos, vistas_hasta, pendientes = None, ahora, 0
    else:
        cursos = cursos_en_alcance(funcionario, periodo)
        vistas_hasta = funcionario.alertas_vistas_hasta
        pendientes = alertas_nuevas(periodo, vistas_hasta, cursos=cursos, hoy=hoy).count()

    recientes = alertas_recientes(periodo, cursos=cursos, hoy=hoy)[:LIMITE_PANEL]
    alertas = [_alerta_del_panel(tarjeta, vistas_hasta) for tarjeta in tarjetas_alerta(recientes)]
    return {"pendientes": pendientes, "corte": ahora, "alertas": alertas}


def marcar_vistas(funcionario, corte=None, ahora=None):
    """Registra que `funcionario` vio las alertas creadas hasta `corte` (por defecto, `ahora`).

    La marca solo avanza: un `corte` anterior a la marca actual no hace nada, y uno futuro se limita a `ahora`.
    Es un UPDATE condicionado (sin leer y reescribir), así que dos pestañas cerrando a la vez no se pisan.
    Cerrar la campana da por vistas todas las alertas creadas hasta el corte, también las que no cabían en el panel.
    """
    ahora = ahora or timezone.now()
    hasta = min(corte, ahora) if corte is not None else ahora
    Funcionario.objects.filter(
        pk=funcionario.pk, alertas_vistas_hasta__lt=hasta,
    ).update(alertas_vistas_hasta=hasta)
