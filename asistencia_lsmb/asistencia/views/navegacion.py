from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme


def volver_seguro(request, destino):
    """Devuelve `destino` solo si es una ruta de este mismo sistema; si no, el listado de justificaciones.

    `destino` viene del parámetro `next` de la URL (o del formulario), que cualquiera puede manipular:
    sin esta revisión, un link como `...?next=https://sitio-falso.cl` mandaría a la persona a otro sitio
    al guardar o al tocar "Volver". Las rutas propias (`/justificaciones/`, con o sin query) pasan sin cambios.
    """
    if destino and url_has_allowed_host_and_scheme(
        destino,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return destino
    return reverse('justificaciones')