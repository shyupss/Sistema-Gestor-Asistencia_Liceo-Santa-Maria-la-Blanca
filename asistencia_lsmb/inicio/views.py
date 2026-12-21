import logging
import secrets

import requests
from authlib.integrations.base_client import OAuthError
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.contrib.auth.decorators import login_not_required, login_required
from django.shortcuts import redirect, render, resolve_url
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from inicio.oauth import OAuthNoConfigurado, cliente_google
from inicio.backends import usuario_tiene_acceso

logger = logging.getLogger(__name__)

# Contrato de errores con backend: cada mensaje de esta página lleva la etiqueta `login`
# y, además, un código. El texto lo escribe backend; el título lo decide este archivo según el código.
#   messages.error(request, "texto para el usuario", extra_tags="login cuenta_no_autorizada")
# Para un código nuevo basta agregar una línea a TITULOS_LOGIN (sin código conocido se usa el título genérico).
ETIQUETA_LOGIN = 'login'
TITULOS_LOGIN = {
    'cuenta_no_autorizada': 'Esta cuenta no tiene acceso',
    'error_google': 'No se pudo iniciar sesión con Google',
}
TITULO_LOGIN_GENERICO = 'No se pudo iniciar sesión'

CLAVE_NEXT_LOGIN = 'login_next_url'


def _mensaje_login(mensajes):
    """Primer mensaje etiquetado `login` -> {'codigo', 'titulo', 'texto'}, o None si no hay ninguno.

    Recibe cualquier iterable de mensajes (en la vista, `messages.get_messages(request)`).
    """
    for mensaje in mensajes:
        etiquetas = (mensaje.extra_tags or '').split()
        if ETIQUETA_LOGIN not in etiquetas:
            continue
        codigo = next((e for e in etiquetas if e != ETIQUETA_LOGIN), '')
        return {
            'codigo': codigo,
            'titulo': TITULOS_LOGIN.get(codigo, TITULO_LOGIN_GENERICO),
            'texto': str(mensaje.message),
        }
    return None


def _destino_seguro(request, destino):
    if destino and url_has_allowed_host_and_scheme(
        destino,
        allowed_hosts={request.get_host()},
        require_https=not settings.DEBUG,
    ):
        return destino
    return resolve_url(settings.LOGIN_REDIRECT_URL)


def _error_login(request, codigo, texto):
    messages.error(request, texto, extra_tags=f'{ETIQUETA_LOGIN} {codigo}')
    return redirect('login')


@login_not_required
@never_cache
def pagina_login(request):
    if request.user.is_authenticated:
        if usuario_tiene_acceso(request.user):
            return redirect(_destino_seguro(request, request.GET.get('next')))
        auth_logout(request)
    mensaje = _mensaje_login(messages.get_messages(request))
    contexto = {
        'google_login_url': reverse('google_login'),
        'contacto_admin_url': (
            f'mailto:{settings.LOGIN_CONTACT_EMAIL}'
            if settings.LOGIN_CONTACT_EMAIL else None
        ),
        'mensaje_login': mensaje,
    }
    return render(request, 'inicio/base.html', contexto)


@login_not_required
@require_POST
@never_cache
def iniciar_login_google(request):
    destino = request.POST.get('next', '')
    request.session[CLAVE_NEXT_LOGIN] = (
        destino if destino and url_has_allowed_host_and_scheme(
            destino,
            allowed_hosts={request.get_host()},
            require_https=not settings.DEBUG,
        ) else ''
    )
    try:
        cliente = cliente_google()
        redirect_uri = settings.GOOGLE_OAUTH_REDIRECT_URI or request.build_absolute_uri(
            reverse('google_callback')
        )
        if not url_has_allowed_host_and_scheme(
            redirect_uri,
            allowed_hosts={request.get_host()},
            require_https=not settings.DEBUG,
        ):
            raise OAuthNoConfigurado('La URI de retorno OAuth no es válida para este sitio.')
        return cliente.authorize_redirect(
            request,
            redirect_uri,
            code_verifier=secrets.token_urlsafe(64),
            prompt='select_account',
        )
    except OAuthNoConfigurado:
        logger.error('OAuth de Google no está configurado correctamente.')
        return _error_login(
            request,
            'error_google',
            'El inicio de sesión no está disponible. Contacte al administrador.',
        )
    except (OAuthError, requests.RequestException, RuntimeError, ValueError):
        logger.exception('No se pudo iniciar el flujo OAuth de Google.')
        return _error_login(
            request,
            'error_google',
            'No fue posible conectar con Google. Inténtelo nuevamente.',
        )


@login_not_required
@require_GET
@never_cache
def callback_google(request):
    try:
        token = cliente_google().authorize_access_token(request)
    except (OAuthError, requests.RequestException, RuntimeError, ValueError, KeyError):
        logger.exception('Falló la respuesta de autenticación de Google.')
        request.session.pop(CLAVE_NEXT_LOGIN, None)
        return _error_login(
            request,
            'error_google',
            'Google no pudo completar el inicio de sesión. Inténtelo nuevamente.',
        )

    usuario = authenticate(request, google_claims=token.get('userinfo'))
    if usuario is None:
        request.session.pop(CLAVE_NEXT_LOGIN, None)
        return _error_login(
            request,
            'cuenta_no_autorizada',
            'Su cuenta de Google no está autorizada para acceder. Use su cuenta institucional o solicite acceso.',
        )

    destino = request.session.pop(CLAVE_NEXT_LOGIN, '')
    auth_login(request, usuario)
    return redirect(_destino_seguro(request, destino))


@login_required
@require_POST
def cerrar_sesion(request):
    auth_logout(request)
    return redirect(settings.LOGOUT_REDIRECT_URL)