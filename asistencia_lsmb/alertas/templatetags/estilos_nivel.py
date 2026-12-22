"""Colores de un nivel de asistencia según su `Estado.color`.

Uso en una plantilla:

    {% load estilos_nivel %}
    {% estilo_nivel alumno.estado_asistencia as estilo %}
    <span class="{{ estilo.insignia }}">...</span>

"""
from django import template

from alertas.models import Estado
from alertas.services.colores_nivel import FAMILIAS_CON_TONOS

register = template.Library()

ESTILO_GRIS = {
    "insignia": "bg-gris-claro text-gris-texto",
    "borde_izq": "border-l-gray-400",
    "rueda": "text-gris-texto",
    "caja": "border-gris-claro bg-gris-claro text-gris-texto hover:border-gris-texto",
    "punto": "bg-gris-iconos",
}


def estilo_de_color(color):
    """Clases de Tailwind para una familia de color de la paleta."""
    if color not in FAMILIAS_CON_TONOS:
        return ESTILO_GRIS
    return {
        "insignia": f"bg-{color}-fondo text-{color}-oscuro",
        "borde_izq": f"border-l-{color}",
        "rueda": f"text-{color}",
        "caja": f"border-{color}-fondo bg-{color}-fondo text-{color}-oscuro hover:border-{color}-oscuro",
        "punto": f"bg-{color}",
    }


def _colores_por_nombre(request):
    """{nombre: color} de todos los niveles, con una sola consulta por petición."""
    colores = getattr(request, "_colores_por_nivel", None)
    if colores is None:
        colores = dict(Estado.objects.values_list("nombre", "color"))
        if request is not None:
            request._colores_por_nivel = colores
    return colores


@register.simple_tag(takes_context=True)
def estilo_nivel(context, nombre):
    """Clases del nivel llamado `nombre` (ver las claves en la cabecera del módulo)."""
    colores = _colores_por_nombre(context.get("request"))
    return estilo_de_color(colores.get(nombre))