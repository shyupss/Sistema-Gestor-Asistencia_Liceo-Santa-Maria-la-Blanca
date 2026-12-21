"""Quién puede usar el módulo de Administración.

Toda vista de `administracion` exige el permiso `cargar_datos` en el rol de la cuenta (además de la sesión, que
ya exige el middleware de login). Sin él responde 403: texto plano en las páginas y JSON `sin_permiso` en las
consultas AJAX (la carga de datos consulta su avance con fetch).
"""
from functools import wraps

from django.http import HttpResponse, JsonResponse

from alertas.queries.alcance_queries import tiene_permiso
from alertas.services.identidad import funcionario_actual

PERMISO_CARGAR_DATOS = "cargar_datos"


def puede_administrar(funcionario):
    """True si el funcionario tiene acceso al sistema y su rol tiene el permiso `cargar_datos`."""
    return funcionario is not None and tiene_permiso(funcionario, PERMISO_CARGAR_DATOS)


def _es_ajax(request):
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in request.headers.get("Accept", "")
    )


def requiere_cargar_datos(vista):
    """Decorador de vistas: solo pasa quien tiene `cargar_datos`. Va como el decorador más externo."""

    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        if puede_administrar(funcionario_actual(request)):
            return vista(request, *args, **kwargs)
        if _es_ajax(request):
            return JsonResponse({"ok": False, "error": "sin_permiso"}, status=403)
        return HttpResponse(
            "No tienes permiso para usar Administración.", status=403, content_type="text/plain; charset=utf-8",
        )

    return envoltura
