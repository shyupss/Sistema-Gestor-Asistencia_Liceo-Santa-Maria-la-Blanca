"""Quién es el funcionario que hace la solicitud autenticada."""


def funcionario_actual(request):
    """Devuelve el funcionario asociado a la sesión, o None si no tiene acceso activo."""
    usuario = getattr(request, "user", None)
    if usuario is None or not usuario.is_authenticated:
        return None
    try:
        cuenta = usuario.cuenta
    except AttributeError:
        return None
    if not cuenta.activo or not cuenta.funcionario.activo:
        return None
    return cuenta.funcionario
