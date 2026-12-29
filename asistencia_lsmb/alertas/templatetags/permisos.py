from django import template

from alertas.queries.alcance_queries import tiene_permiso
from alertas.services.identidad import funcionario_actual

register = template.Library()


@register.simple_tag(takes_context=True)
def puede_tener_permiso(context, codigo):
    request = context.get("request")
    if request is None:
        return False

    permisos = getattr(request, "_permisos_plantilla", None)
    if permisos is None:
        permisos = {}
        request._permisos_plantilla = permisos
    if codigo not in permisos:
        permisos[codigo] = tiene_permiso(funcionario_actual(request), codigo)
    return permisos[codigo]
