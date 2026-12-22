"""Quién es el funcionario que hace la solicitud autenticada.

Hay dos identidades:
- la real (`funcionario_real`): la cuenta con la que se inició sesión.
- la efectiva (`funcionario_actual`): la real, salvo que quien tiene el permiso «ver_como_otro_rol» haya activado
  «Ver como» (alertas/services/ver_como.py); entonces es una identidad simulada con el rol y los cursos elegidos.

Todo el sistema decide permisos y alcance con la efectiva. Solo «Ver como» mismo (quién puede usarlo y cómo se sale)
mira la real.
"""
from alertas.funcionario_simulado import FuncionarioSimulado
from alertas.models import Rol
from alertas.queries.alcance_queries import tiene_permiso
from alertas.services import ver_como


def funcionario_real(request):
    """El funcionario de la cuenta con la que se inició sesión, o None si no tiene acceso activo."""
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


def puede_ver_como(request):
    """True si la cuenta real de la sesión tiene el permiso de usar «Ver como».

    Se calcula una vez por solicitud: el menú de escritorio y el móvil lo preguntan en la misma página.
    """
    guardado = getattr(request, "_puede_ver_como", None)
    if guardado is None:
        real = funcionario_real(request)
        guardado = real is not None and tiene_permiso(real, ver_como.PERMISO_VER_COMO)
        request._puede_ver_como = guardado
    return guardado


def simulacion_de(request):
    """La identidad simulada de la solicitud, o None si «Ver como» no está activo o ya no corresponde.

    No corresponde si la cuenta real perdió el permiso o el rol elegido dejó de existir: en ese caso se ignora lo
    guardado en la sesión, sin error.
    """
    guardado = ver_como.datos_guardados(request)
    if guardado is None:
        return None
    real = funcionario_real(request)
    if real is None or not tiene_permiso(real, ver_como.PERMISO_VER_COMO):
        return None
    rol_id, curso_ids = guardado
    rol = Rol.objects.filter(pk=rol_id).first()
    if rol is None:
        return None
    return FuncionarioSimulado(rol=rol, curso_ids=curso_ids, real=real)


def funcionario_actual(request):
    """Funcionario efectivo de la solicitud (simulado si «Ver como» está activo), o None sin acceso activo."""
    return simulacion_de(request) or funcionario_real(request)
