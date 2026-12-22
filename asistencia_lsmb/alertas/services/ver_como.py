"""«Ver como»: quien tiene el permiso `ver_como_otro_rol` ve el sistema como lo vería un rol, para probar vistas.

Se guarda en la sesión del navegador el rol y, si el rol ve cursos seleccionados, los cursos elegidos. Mientras está
activo, `funcionario_actual` (alertas/services/identidad.py) devuelve una identidad simulada con ese rol y esos
cursos, y todo el sistema decide permisos y alcance con ella. Es solo lectura: inicio/middleware.py rechaza
cualquier escritura. El permiso siempre se comprueba contra la cuenta real, así que salir siempre es posible.
"""
CLAVE_SESION = "ver_como"
PERMISO_VER_COMO = "ver_como_otro_rol"


def activar(request, rol, cursos=()):
    """Empieza (o cambia) la simulación: `rol` con los `cursos` dados (solo cuentan si el rol ve cursos seleccionados)."""
    request.session[CLAVE_SESION] = {"rol_id": rol.pk, "cursos": sorted({curso.pk for curso in cursos})}


def desactivar(request):
    """Termina la simulación. No exige permiso: quien quiere salir siempre puede."""
    request.session.pop(CLAVE_SESION, None)


def datos_guardados(request):
    """(rol_id, [curso_id, ...]) de la sesión, o None si no hay simulación o los datos no sirven."""
    sesion = getattr(request, "session", None)
    datos = sesion.get(CLAVE_SESION) if sesion is not None else None
    if not isinstance(datos, dict):
        return None
    rol_id = datos.get("rol_id")
    cursos = datos.get("cursos", [])
    if isinstance(rol_id, bool) or not isinstance(rol_id, int) or not isinstance(cursos, list):
        return None
    return rol_id, [pk for pk in cursos if isinstance(pk, int) and not isinstance(pk, bool)]
