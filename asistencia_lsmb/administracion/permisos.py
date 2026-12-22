"""Quién puede usar el módulo de Administración.

Toda vista de `administracion` exige el permiso `cargar_datos` en el rol de la cuenta (además de la sesión, que
ya exige el middleware de login). Sin él responde 403: texto plano en las páginas y JSON `sin_permiso` en las
consultas AJAX (la carga de datos consulta su avance con fetch).

Las pantallas de Accesos (roles y cuentas) piden además `gestionar_accesos`, que es otro permiso: quien carga datos
no puede por eso crear roles ni darse permisos.
"""
from functools import wraps

from django.http import HttpResponse, JsonResponse

from alertas.queries.alcance_queries import tiene_permiso
from alertas.services.identidad import funcionario_actual

PERMISO_CARGAR_DATOS = "cargar_datos"
PERMISO_GESTIONAR_ACCESOS = "gestionar_accesos"


def puede_administrar(funcionario):
    """True si el funcionario tiene acceso al sistema y su rol tiene el permiso `cargar_datos`."""
    return funcionario is not None and tiene_permiso(funcionario, PERMISO_CARGAR_DATOS)


def _es_ajax(request):
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in request.headers.get("Accept", "")
    )


def puede_gestionar_accesos(funcionario):
    """True si el funcionario tiene acceso al sistema y su rol tiene el permiso `gestionar_accesos`."""
    return funcionario is not None and tiene_permiso(funcionario, PERMISO_GESTIONAR_ACCESOS)


def _requiere(autorizado, mensaje):
    """Decorador de vistas: solo pasa quien cumple `autorizado(funcionario)`; si no, 403 con `mensaje`."""

    def decorador(vista):
        @wraps(vista)
        def envoltura(request, *args, **kwargs):
            if autorizado(funcionario_actual(request)):
                return vista(request, *args, **kwargs)
            if _es_ajax(request):
                return JsonResponse({"ok": False, "error": "sin_permiso"}, status=403)
            return HttpResponse(mensaje, status=403, content_type="text/plain; charset=utf-8")

        return envoltura

    return decorador


# `autorizado` se resuelve al atender cada solicitud (no al decorar): así lo que se cambie en este módulo se nota.
requiere_cargar_datos = _requiere(
    lambda funcionario: puede_administrar(funcionario), "No tienes permiso para usar Administración.",
)
requiere_cargar_datos.__doc__ = "Decorador de vistas: solo pasa quien tiene `cargar_datos`. Va como el decorador más externo."

requiere_gestionar_accesos = _requiere(
    lambda funcionario: puede_gestionar_accesos(funcionario), "No tienes permiso para gestionar accesos.",
)
requiere_gestionar_accesos.__doc__ = (
    "Decorador de vistas: solo pasa quien tiene `gestionar_accesos`. Va como el decorador más externo."
)
