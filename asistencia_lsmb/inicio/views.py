from django.conf import settings
from django.contrib import messages
from django.shortcuts import render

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

# [TEMPORAL] Mensaje que muestra `/?estado=error` (solo con DEBUG) para ver el estado de error sin backend.
# Al integrar OAuth: borrar esta constante, el bloque `if ... settings.DEBUG ...` de `pagina_login`
# y la clase `TemporalesTests` de test_login.py.
MENSAJE_DE_PRUEBA = {
    'codigo': 'cuenta_no_autorizada',
    'titulo': TITULOS_LOGIN['cuenta_no_autorizada'],
    'texto': 'La cuenta usuario@gmail.com no pertenece al liceo o no está autorizada. '
             'Use su cuenta institucional o solicite acceso.',
}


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


def pagina_login(request):
    # TODO(backend): si request.user.is_authenticated -> redirect(settings.LOGIN_REDIRECT_URL)
    # (este es el uso definitivo de `settings`; el import se queda aunque se borre la ayuda de pruebas).

    mensaje = _mensaje_login(messages.get_messages(request))

    # [TEMPORAL] Ayuda de pruebas: `/?estado=error` con DEBUG. Un mensaje real siempre manda sobre ella.
    if mensaje is None and settings.DEBUG and request.GET.get('estado') == 'error':
        mensaje = MENSAJE_DE_PRUEBA

    contexto = {
        # TODO(backend): URL que inicia el login con Google (el botón la envía por POST).
        # La variable es definitiva; el valor None es temporal: mientras sea None el botón no envía nada y solo
        # simula la espera (ver boton-google.html) para poder validar el diseño.
        'google_login_url': None,
        # TODO(D8): destino de "contacte al administrador" (por ejemplo 'mailto:...').
        # La variable es definitiva; con None el enlace queda en '#' (temporal).
        'contacto_admin_url': None,

        'mensaje_login': mensaje,
    }
    return render(request, 'inicio/base.html', contexto)