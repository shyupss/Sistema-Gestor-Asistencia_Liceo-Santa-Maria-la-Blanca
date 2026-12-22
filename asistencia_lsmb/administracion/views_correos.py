"""Simulador de correos de alertas: ver el correo de cada destinatario y enviarlo de prueba a una dirección escrita.

Toda vista exige `cargar_datos` (decorador más externo). Los envíos son POST y, mientras «Ver como» está activo,
el middleware de solo lectura los rechaza. Nada de aquí escribe en la base de datos: los correos de prueba no
registran Notificacion.
"""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from administracion.permisos import requiere_cargar_datos
from administracion.services import simulador_correos as simulador
from alertas.services.envio_alertas import ENVIADO, FALLIDO, SIN_CONTENIDO
from alertas.services.identidad import funcionario_real

CLAVE_DESTINO = "simulador_correos_destino"


def _plural(cantidad, singular, plural):
    return f"{cantidad} {singular if cantidad == 1 else plural}"


def _destino_escrito(request):
    """La dirección del formulario, validada; si es inválida deja el error en los mensajes y devuelve None."""
    try:
        destino = simulador.validar_destino(request.POST.get("destino"))
    except ValidationError as error:
        messages.error(request, error.messages[0])
        return None
    request.session[CLAVE_DESTINO] = destino
    return destino


def _destino_para_mostrar(request):
    return request.session.get(CLAVE_DESTINO) or simulador.destino_sugerido(funcionario_real(request))


@requiere_cargar_datos
def simulador_correos(request):
    hoy = timezone.localdate()
    filas = simulador.filas_destinatarios(hoy)
    return render(request, "administracion/correos.html", {
        "page_title": "Simulador de correos",
        "filas": filas,
        "con_contenido": sum(fila.con_contenido for fila in filas),
        "hay_periodo": simulador.hay_periodo_vigente(hoy),
        "destino": _destino_para_mostrar(request),
    })


@requiere_cargar_datos
def simulador_correo_vista_previa(request, funcionario_id):
    fila = simulador.fila_de(funcionario_id)
    if fila is None:
        raise Http404("Ese funcionario no recibe alertas por correo.")
    return render(request, "administracion/correo_vista_previa.html", {
        "page_title": "Vista previa del correo",
        "fila": fila,
        "correo": simulador.correo_de_prueba(fila) if fila.con_contenido else None,
        "destino": _destino_para_mostrar(request),
    })


@requiere_cargar_datos
@require_POST
def simulador_correo_enviar(request, funcionario_id):
    fila = simulador.fila_de(funcionario_id)
    if fila is None:
        raise Http404("Ese funcionario no recibe alertas por correo.")
    destino = _destino_escrito(request)
    if destino is not None:
        resultado = simulador.enviar_prueba(fila, destino)
        nombre = fila.funcionario.nombre
        if resultado == ENVIADO:
            messages.success(request, f"Correo de prueba de {nombre} enviado a {destino}.")
        elif resultado == SIN_CONTENIDO:
            messages.error(request, f"{nombre} no tiene alertas que informar hoy: no hay nada que enviar.")
        else:
            messages.error(
                request,
                f"No se pudo enviar el correo de prueba de {nombre}. Revisa la configuración del correo del servidor.",
            )
    return redirect("simulador_correos")


@requiere_cargar_datos
@require_POST
def simulador_correos_enviar_todos(request):
    destino = _destino_escrito(request)
    if destino is not None:
        resultado = simulador.enviar_pruebas(destino)
        if resultado.enviados:
            messages.success(
                request,
                f"{_plural(resultado.enviados, 'correo de prueba enviado', 'correos de prueba enviados')} a {destino}.",
            )
        if resultado.fallidos:
            messages.error(
                request,
                f"No se pudo enviar {_plural(resultado.fallidos, 'correo', 'correos')}. "
                "Revisa la configuración del correo del servidor.",
            )
        if not resultado.enviados and not resultado.fallidos:
            messages.error(request, "Ningún destinatario tiene alertas que informar hoy: no se envió nada.")
    return redirect("simulador_correos")
