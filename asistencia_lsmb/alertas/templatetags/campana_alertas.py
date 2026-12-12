"""Campana de notificaciones del header: badge de alertas sin revisar y panel con las alertas recientes.

Uso (templates/components/base/header.html):

    {% load campana_alertas %}
    {% campana_alertas %}

Es un `inclusion_tag` (y no un context processor ni un endpoint) por tres razones:
  * el HTML llega armado en la misma respuesta de la página: el badge no "aparece tarde" ni hay una petición extra;
  * no hay que tocar settings.py;
  * la consulta sólo corre en las páginas que realmente dibujan el header (un context processor correría en todos
    los renders de cualquier template).

Si falla la carga de datos la campana se degrada (sin badge, el panel muestra un aviso de error) y se registra el error
en el log: una falla de la campana no debe tumbar todas las páginas del sitio.

Contrato de datos que recibe el template (lo que debe entregar `_datos_campana`; ver campana.html y fila-alerta.html):

    pendientes   int   alertas vigentes sin revisar del usuario (TODAS, no solo las del panel): es el número del badge
    alertas      list  hasta MAX_ALERTAS_PANEL alertas, de la más reciente a la más antigua, cada una con:
                         id              int
                         nueva           bool  sin revisar: se dibuja con punto azul y nombre en semibold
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
"""
import logging
from datetime import timedelta

from django import template
from django.utils import timezone

logger = logging.getLogger(__name__)
register = template.Library()

MAX_ALERTAS_PANEL = 10
TOPE_BADGE = 99
FAMILIAS_DE_COLORES = frozenset({'verde', 'amarillo', 'rojo', 'azul', 'violeta', 'naranja', 'turquesa', 'rosa'})

# ---------------------------------------------------------------------------------------------------------------
# BLOQUE DE PRUEBAS (gracias claude)
# TODO(backend): eliminar este bloque al conectar los datos reales (fase 5)
# ---------------------------------------------------------------------------------------------------------------
# Escenario que simula el mock. Cámbialo para ver cada estado de la campana:
#   'normal'           badge "3"; 10 alertas en el panel, las 3 más recientes con punto azul
#   'revisadas'        sin badge; 10 alertas ya revisadas (sin punto azul)
#   'una'              badge "1"; una sola alerta, nueva
#   'pocas'            badge "2"; 3 alertas en el panel, 2 nuevas (el panel se encoge, sin scroll)
#   'muchas'           badge "99+" (120 sin revisar); las 10 alertas del panel son nuevas
#   'fuera_del_panel'  badge "5", pero solo 2 alertas nuevas entre las 10 del panel (las otras 3 son más antiguas)
#   'vacio'            sin alertas: "No hay alertas recientes"
#   'limites'          nombres largos, alerta sin estado anterior y los 9 colores de nivel (incluido gris)
#   'error'            falla la carga: aviso de error en el panel y el detalle queda en el log
ESCENARIO_PRUEBA = 'pocas'

# escenario: (pendientes del badge, alertas en el panel, cuántas de ellas son nuevas)
_ESCENARIOS = {
    'normal': (3, 10, 3),
    'revisadas': (0, 10, 0),
    'una': (1, 1, 1),
    'pocas': (2, 3, 2),
    'muchas': (120, 10, 10),
    'fuera_del_panel': (5, 10, 2),
    'vacio': (0, 0, 0),
    'limites': (3, 10, 3),
}

_CRITICO = {'nombre': 'Crítico', 'color': 'rojo'}
_ATENCION = {'nombre': 'Atención', 'color': 'amarillo'}

# (alumno_id, nombre, rut, nivel_romano, grupo, nivel, nivel_anterior, porcentaje, días atrás)
# Los 9 primeros alumnos son los mismos de la página de alertas (así "Ver perfil" lleva a los mismos perfiles)
_ALERTAS_PRUEBA = [
    (1, 'Eduardo Montecinos Gática', '12.345.678-9', 'IV', 'B', _CRITICO, 'Atención', '72%', 0),
    (2, 'Matías Soto Lomboy', '12.345.678-9', 'IV', 'A', _CRITICO, 'Atención', '68%', 0),
    (3, 'Diego Soto Vergara', '12.345.678-9', 'III', 'A', _ATENCION, 'Adecuado', '81%', 1),
    (4, 'Valentina Pérez Muñoz', '12.345.678-9', 'II', 'B', _ATENCION, 'Adecuado', '79%', 1),
    (5, 'Martina González Rojas', '12.345.678-9', 'I', 'C', _CRITICO, 'Atención', '71%', 2),
    (6, 'Tomás Muñoz Araya', '12.345.678-9', 'II', 'A', _ATENCION, 'Adecuado', '83%', 3),
    (7, 'Sofía Morales Díaz', '12.345.678-9', 'III', 'B', _ATENCION, 'Adecuado', '80%', 4),
    (8, 'Benjamín Torres Silva', '12.345.678-9', 'I', 'B', _CRITICO, 'Atención', '70%', 5),
    (9, 'Camila Rojas Vera', '12.345.678-9', 'IV', 'B', _ATENCION, 'Adecuado', '82%', 6),
    (10, 'Josefa Contreras Núñez', '12.345.678-9', 'II', 'C', _ATENCION, 'Adecuado', '84%', 8),
]

# Escenario 'limites': (color, nombre del nivel, nivel anterior) para las 9 primeras alertas, una por color de `Estado.COLORES`
_NIVELES_LIMITES = [
    ('rojo', 'Crítico', 'Atención'),
    ('amarillo', 'Atención', None),  # sin estado anterior: la línea de asistencia no lleva "→"
    ('gris', 'Observación', 'Adecuado'),  # gris: sin tonos `fondo` / `oscuro` en la paleta
    ('verde', 'Recuperado', 'Atención'),
    ('azul', 'Seguimiento', 'Adecuado'),
    ('violeta', 'Seguimiento especial', 'Adecuado'),  # 20 caracteres: el máximo de `Estado.nombre`
    ('naranja', 'Riesgo', 'Atención'),
    ('turquesa', 'Monitoreo', 'Adecuado'),
    ('rosa', 'Prioritario', 'Atención'),
]


def _alertas_prueba(cantidad, nuevas):
    hoy = timezone.localdate()
    alertas = []
    for i, (alumno_id, nombre, rut, romano, grupo, nivel, anterior, porcentaje, dias) in enumerate(_ALERTAS_PRUEBA[:cantidad]):
        alertas.append({
            'id': i + 1,
            'nueva': i < nuevas,
            'alumno': {'id': alumno_id, 'nombre': nombre, 'rut': rut},
            'curso': {'nivel_romano': romano, 'grupo': grupo},
            'nivel': dict(nivel),
            'nivel_anterior': anterior,
            'porcentaje': porcentaje,
            'fecha': hoy - timedelta(days=dias),
        })
    return alertas


def _aplicar_limites(alertas):
    for alerta, (color, nombre, anterior) in zip(alertas, _NIVELES_LIMITES):
        alerta['nivel'] = {'nombre': nombre, 'color': color}
        alerta['nivel_anterior'] = anterior
    # Nombres que no caben en una línea: se cortan con "…"
    alertas[0]['alumno']['nombre'] = 'María Fernanda de los Ángeles Valenzuela-Echeverría'
    alertas[5]['alumno']['nombre'] = 'Juan Pablo Ignacio Fuenzalida de la Hoz'


def _datos_prueba():
    if ESCENARIO_PRUEBA == 'error':
        raise RuntimeError('Falla simulada de la campana (ESCENARIO_PRUEBA = "error")')
    pendientes, cantidad, nuevas = _ESCENARIOS[ESCENARIO_PRUEBA]
    alertas = _alertas_prueba(cantidad, nuevas)
    if ESCENARIO_PRUEBA == 'limites':
        _aplicar_limites(alertas)
    return {'pendientes': pendientes, 'alertas': alertas[:MAX_ALERTAS_PANEL]}
# ---------------------------------------------------------------------------------------------------------------


def etiqueta_badge(pendientes):
    return f'{TOPE_BADGE}+' if pendientes > TOPE_BADGE else str(pendientes)


def texto_pie(cantidad):
    """Pie del panel según cuántas alertas se muestran ('' = no hay pie)."""
    if cantidad == 0:
        return ''
    if cantidad == 1:
        return 'Mostrando 1 alerta'
    if cantidad < MAX_ALERTAS_PANEL:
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
    """Datos de la campana para quien hace la petición (contrato en el docstring del módulo).

    TODO(backend) (fase 5): reemplazar el mock por datos reales de la app `alertas`:
      * período: `periodo_actual()`
      * alcance: `funcionario_actual(request)` + `cursos_en_alcance(...)` (si no hay funcionario, todas las alertas)
      * `pendientes`: conteo de alertas vigentes sin revisar
      * `alertas`: las `MAX_ALERTAS_PANEL` más recientes (vigentes, revisadas o no)
    """
    return _datos_prueba()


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
    datos['etiqueta_badge'] = etiqueta_badge(datos['pendientes'])
    datos['texto_pie'] = texto_pie(len(datos['alertas']))
    # Ids de las alertas nuevas: campana.js los usa para quitar el punto azul de "no revisada" cuando se cierra el panel
    datos['ids_nuevas'] = [alerta['id'] for alerta in datos['alertas'] if alerta['nueva']]
    return datos