"""Piezas de interfaz de «Ver como» (alertas/services/ver_como.py).

- `{% banner_ver_como %}`: el aviso amarillo con el rol y los cursos simulados y los botones «Cambiar» y «Salir».
  No muestra nada si no hay simulación.
- `{% puede_ver_como as variable %}`: True si la cuenta real tiene el permiso (para mostrar el acceso en el menú).
"""
from django import template
from django.middleware.csrf import get_token

from academico.models import Curso
from alertas.models import Rol
from alertas.services import identidad

register = template.Library()


@register.inclusion_tag("alertas/components/ver_como/banner.html", takes_context=True)
def banner_ver_como(context):
    request = context.get("request")
    simulado = identidad.simulacion_de(request) if request is not None else None
    if simulado is None:
        return {"simulado": None}
    cursos = []
    if simulado.rol.alcance == Rol.ALCANCE_SELECCIONADOS:
        cursos = list(Curso.objects.filter(pk__in=simulado.curso_ids).order_by("nivel", "grupo"))
    return {"simulado": simulado, "cursos": cursos, "csrf": get_token(request), "next": request.get_full_path()}


@register.simple_tag(takes_context=True, name="puede_ver_como")
def puede_ver_como_tag(context):
    request = context.get("request")
    return request is not None and identidad.puede_ver_como(request)
