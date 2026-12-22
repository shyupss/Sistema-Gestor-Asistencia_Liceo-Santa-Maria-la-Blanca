from django.contrib.auth.middleware import LoginRequiredMiddleware as DjangoLoginRequiredMiddleware
from django.contrib.auth import SESSION_KEY, logout
from django.http import HttpResponse, JsonResponse
from django.utils.deprecation import MiddlewareMixin

from alertas.services.identidad import simulacion_de
from inicio.backends import usuario_tiene_acceso


class LoginRequiredMiddleware(DjangoLoginRequiredMiddleware):
    """Protege la aplicación y deja que el admin gestione su autenticación propia."""

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.path_info == "/admin" or request.path_info.startswith("/admin/"):
            return None
        if request.session.get(SESSION_KEY) and not request.user.is_authenticated:
            logout(request)
        if request.user.is_authenticated:
            if usuario_tiene_acceso(request.user):
                return None
            logout(request)
        return super().process_view(request, view_func, view_args, view_kwargs)


class VerComoSoloLecturaMiddleware(MiddlewareMixin):
    """Mientras «Ver como» está activo, el sistema es de solo lectura.

    Se ve el sistema como otro rol, pero lo que se guardara quedaría a nombre de otra persona (pasar lista, revisar
    una alerta) o cambiaría lo de ella (la marca de «vistas» de la campana). Por eso se rechaza todo método que
    escribe, salvo cambiar de rol, salir de «Ver como» y cerrar sesión. Si la simulación ya no corresponde (la cuenta
    perdió el permiso), no hay nada que bloquear.
    """

    METODOS_DE_LECTURA = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
    VISTAS_PERMITIDAS = frozenset({"ver_como", "ver_como_salir", "logout"})

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method in self.METODOS_DE_LECTURA:
            return None
        if request.resolver_match is not None and request.resolver_match.view_name in self.VISTAS_PERMITIDAS:
            return None
        if simulacion_de(request) is None:
            return None
        # Los fetch de escritura del frontend (campana, revisión, configuración) mandan JSON y esperan JSON.
        if (
            request.content_type == "application/json"
            or request.headers.get("X-Requested-With") == "XMLHttpRequest"
            or "application/json" in request.headers.get("Accept", "")
        ):
            return JsonResponse({"ok": False, "error": "modo_solo_lectura"}, status=403)
        return HttpResponse(
            "Estás viendo el sistema como otro rol («Ver como»), que es solo lectura. "
            "Sal de «Ver como» para hacer cambios.",
            status=403, content_type="text/plain; charset=utf-8",
        )
