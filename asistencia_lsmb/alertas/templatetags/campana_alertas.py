"""Campana de notificaciones del header: badge de alertas sin revisar y panel con las alertas recientes.

Uso (templates/components/base/header.html):

    {% load campana_alertas %}
    {% campana_alertas %}

Es un `inclusion_tag` (y no un context processor ni un endpoint) por tres razones:
  * el HTML llega armado en la misma respuesta de la página: el badge no "aparece tarde" ni hay una petición extra;
  * no hay que tocar settings.py;
  * la consulta solo corre en las páginas que realmente dibujan el header (un context processor correría en todos
    los renders de cualquier template).

Si falla la carga de datos la campana se degrada (sin badge, el panel muestra un aviso de error) y se registra el error
en el log: una falla de la campana no debe tumbar todas las páginas del sitio.

Contrato de datos que recibe el template (lo que debe entregar `_datos_campana`; ver campana.html y fila-alerta.html):

    pendientes   int   alertas nuevas del usuario (vigentes, sin revisar, creadas desde lo último que vio; TODAS, no solo
                       las del panel): es el número del badge
    alertas      list  hasta LIMITE_PANEL alertas, de la más reciente a la más antigua, cada una con:
                         id              int
                         nueva           bool  nueva para el usuario: se dibuja con punto azul y nombre en semibold
                         alumno          {"id": int, "nombre": str, "rut": str}
                         curso           {"nivel_romano": "IV", "grupo": "B"}
                         nivel           {"nombre": "Crítico", "color": "rojo"}  (color = valor de `Estado.color`)
                         nivel_anterior  str | None  (None si no hay estado anterior)
                         porcentaje      str   ya formateado, p. ej. "72%"
                         fecha           date  (día local de creación de la alerta)

Lo que agrega `campana_alertas` antes de dibujar (quien arma los datos no tiene que ocuparse de esto):

    error            bool  True si falló la carga (el panel muestra el aviso de error)
    alertas[].nivel  recibe además `fondo` y `texto`: clases de Tailwind del ícono y la insignia (ver `clases_nivel`)
    etiqueta_badge   str   "3", "99+"
    texto_pie        str   texto del pie del panel según la cantidad de alertas ('' = sin pie)
    ids_nuevas       list  ids de las alertas nuevas (campana.js las usa para quitar el punto azul al cerrar)
    request          el request de la página (un inclusion_tag no hereda el contexto; lo usa el enlace "Ver perfil")

Opcionales (los entrega _datos_campana; si faltan quedan vacíos y no se avisa al servidor):

    corte        str   instante ISO en que se armó la página (campana.js lo devuelve al avisar "ya vi las alertas")
    url_vistas   str   URL del endpoint POST que guarda ese aviso
    csrf         str   token CSRF para ese POST
"""
import logging

from django import template
from django.middleware.csrf import get_token
from django.urls import reverse

from alertas.queries.campana_queries import LIMITE_PANEL
from alertas.services.campana_service import datos_campana
from alertas.services.identidad import funcionario_actual

logger = logging.getLogger(__name__)
register = template.Library()

TOPE_BADGE = 99
FAMILIAS_DE_COLORES = frozenset({'verde', 'amarillo', 'rojo', 'azul', 'violeta', 'naranja', 'turquesa', 'rosa'})


def etiqueta_badge(pendientes):
    return f'{TOPE_BADGE}+' if pendientes > TOPE_BADGE else str(pendientes)


def texto_pie(cantidad):
    """Pie del panel según cuántas alertas se muestran ('' = no hay pie)."""
    if cantidad == 0:
        return ''
    if cantidad == 1:
        return 'Mostrando 1 alerta'
    if cantidad < LIMITE_PANEL:
        return f'Mostrando {cantidad} alertas'
    return f'Mostrando las {cantidad} alertas más recientes'


def clases_nivel(color):
    """(fondo, texto) de Tailwind para el ícono y la insignia de un nivel.

    Las familias con tonos `fondo` y `oscuro` usan el par habitual (p. ej. bg-rojo-fondo / text-rojo-oscuro). `gris` y
    cualquier valor desconocido usan un gris legible: sin esto saldrían sin fondo y con el color de texto heredado.
    """
    if color in FAMILIAS_DE_COLORES:
        return f'bg-{color}-fondo', f'text-{color}-oscuro'
    return 'bg-gris-claro', 'text-negro-texto'


def _con_clases_nivel(alerta):
    fondo, texto = clases_nivel(alerta['nivel']['color'])
    return {**alerta, 'nivel': {**alerta['nivel'], 'fondo': fondo, 'texto': texto}}


def _datos_campana(request):
    """Datos de la campana para quien hace la petición (contrato en el docstring del módulo)."""
    datos = datos_campana(funcionario_actual(request))
    # Para el aviso "ya vi las alertas" (campana.js): el instante en que se armaron los datos, el endpoint y el token CSRF
    datos['corte'] = datos['corte'].isoformat()
    datos['url_vistas'] = reverse('campana_marcar_vistas')
    datos['csrf'] = get_token(request) if request is not None else ''
    return datos


@register.inclusion_tag('alertas/components/campana/campana.html', takes_context=True)
def campana_alertas(context):
    request = context.get('request')
    try:
        datos = _datos_campana(request)
        datos['alertas'] = [_con_clases_nivel(alerta) for alerta in datos['alertas']]
        datos['error'] = False
    except Exception:
        # Cualquier falla (consulta, datos mal formados) deja la campana en modo error en vez de romper la página
        logger.exception('No se pudieron cargar las notificaciones de la campana')
        datos = {'pendientes': 0, 'alertas': [], 'error': True}
    datos['request'] = request
    for clave in ('corte', 'url_vistas', 'csrf'):
        datos.setdefault(clave, '')
    datos['etiqueta_badge'] = etiqueta_badge(datos['pendientes'])
    datos['texto_pie'] = texto_pie(len(datos['alertas']))
    datos['ids_nuevas'] = [alerta['id'] for alerta in datos['alertas'] if alerta['nueva']]
    return datos