"""Lista de alertas de las fichas del alumno y del curso, con el botón para marcarlas como revisadas.

Uso (academico/perfiles/components/alumno/alertas.html y .../curso/alertas.html):

    {% load ficha_alertas %}
    {% lista_alertas_ficha alertas %}                      {# ficha del alumno #}
    {% lista_alertas_ficha alertas mostrar_alumno=True %}  {# ficha del curso: cada fila nombra al alumno #}

`alertas` es el queryset de alertas, ya ordenado. El tag arma las filas
(alertas.services.ficha_alertas) y dibuja alertas/components/ficha/lista-alertas.html.

Es un `inclusion_tag` con contexto, como la campana del header: el HTML llega armado en la misma
respuesta y no hay que tocar las vistas. Del request saca quién mira la ficha
(`funcionario_actual`) para ofrecer el botón solo a quien puede revisar, y el token CSRF
que el componente envía a POST /alertas/<id>/revisar/. Sin request no hay botones.
"""
from django import template
from django.middleware.csrf import get_token

from alertas.services.alertas_service import NOTA_MAXIMA
from alertas.services.ficha_alertas import filas_alertas
from alertas.services.identidad import funcionario_actual

register = template.Library()


@register.inclusion_tag("alertas/components/ficha/lista-alertas.html", takes_context=True)
def lista_alertas_ficha(context, alertas, mostrar_alumno=False):
    request = context.get("request")
    funcionario = funcionario_actual(request) if request is not None else None
    filas = filas_alertas(alertas, funcionario)
    hay_revisables = any(fila["puede_revisar"] for fila in filas)
    return {
        "filas": filas,
        # Para que `estilo_nivel` consulte los colores una sola vez por página.
        "request": request,
        "hay_revisables": hay_revisables,
        "nota_maxima": NOTA_MAXIMA,
        "mostrar_alumno": mostrar_alumno,
        # Para que "volver" en la ficha del alumno regrese a esta página.
        "volver": request.get_full_path() if request is not None else "",
        "csrf": get_token(request) if hay_revisables else "",
    }