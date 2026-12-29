"""Variables disponibles en todas las plantillas."""
from django.conf import settings


def estilos(request):
    """En desarrollo (DEBUG) Tailwind se arma en el navegador, así una clase nueva se ve sin compilar.

    Con DEBUG apagado se usa static/css/tailwind.css, ya compilado (carpeta estilos/), sin depender de internet.
    """
    return {"tailwind_en_navegador": settings.DEBUG}
