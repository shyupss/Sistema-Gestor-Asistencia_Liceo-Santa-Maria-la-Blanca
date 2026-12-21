from django.contrib.auth.middleware import LoginRequiredMiddleware as DjangoLoginRequiredMiddleware
from django.contrib.auth import SESSION_KEY, logout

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