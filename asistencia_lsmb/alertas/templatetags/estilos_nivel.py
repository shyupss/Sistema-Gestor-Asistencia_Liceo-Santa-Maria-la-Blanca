"""Colores de un nivel de asistencia según su `Estado.color`.

Uso en una plantilla:

    {% load estilos_nivel %}
    {% estilo_nivel alumno.estado_asistencia as estilo %}
    <span class="{{ estilo.insignia }}">...</span>

"""
from django import template

from alertas.models import Estado
from alertas.services.colores_nivel import FAMILIAS_CON_TONOS
from alertas.services.configuracion_service import puede_configurar
from alertas.services.identidad import funcionario_actual

register = template.Library()

ESTILO_GRIS = {
    "insignia": "bg-gris-claro text-gris-texto",
    "texto": "text-gris-texto",
    "borde_izq": "border-l-gray-400",
    "rueda": "text-gris-texto",
    "borde": "border-gris-texto",
    "punto": "bg-gris-iconos",
}


def estilo_de_color(color):
    """Clases de Tailwind para una familia de color de la paleta."""
    if color not in FAMILIAS_CON_TONOS:
        return ESTILO_GRIS
    return {
        "insignia": f"bg-{color}-fondo text-{color}-oscuro",
        "texto": f"text-{color}-oscuro",
        "borde_izq": f"border-l-{color}",
        "rueda": f"text-{color}",
        "borde": f"border-{color}",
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


@register.simple_tag(takes_context=True)
def bloque_por_nivel(context, conteos):
    """Datos del bloque "por nivel de asistencia" a partir de `{nombre: cantidad}`.

    Con hasta 4 niveles van en una fila de recuadros altos; con 5 o más, en dos
    filas compactas. "Sin datos" y "Sin configurar" no son niveles y solo se
    incluyen si tienen registros (o son el filtro activo, para poder quitarlo).
    """
    request = context.get("request")
    colores = _colores_por_nombre(request)
    filtro = context.get("estado_filtro")
    niveles, sin_nivel = [], []
    for nombre, cantidad in conteos.items():
        fila = {"nombre": nombre, "cantidad": cantidad, "estilo": estilo_de_color(colores.get(nombre))}
        if nombre in colores:
            niveles.append(fila)
        elif cantidad or nombre == filtro:
            sin_nivel.append(fila)

    if not niveles:
        # El estado vacío ya dice que no hay umbrales
        sin_nivel = [f for f in sin_nivel if f["nombre"] != "Sin configurar" or f["nombre"] == filtro]
    compacto = len(niveles) > 4
    columnas = (len(niveles) + 1) // 2 if compacto else len(niveles)
    # En móvil no caben 4 columnas sin cortar nombres.
    columnas_movil = min(columnas, 3) if compacto else (2 if columnas == 4 else columnas)
    return {
        "niveles": niveles,
        "sin_nivel": sin_nivel,
        "total": sum(conteos.values()),
        "compacto": compacto,
        "columnas": columnas,
        "columnas_movil": columnas_movil,
        # Solo importa en el estado sin umbrales.
        "puede_configurar": not niveles and puede_configurar(funcionario_actual(request)),
    }