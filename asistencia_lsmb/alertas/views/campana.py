"""Endpoint de la campana del header: el funcionario ya vio sus alertas."""
import json

from django.contrib.auth.decorators import login_not_required
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from alertas.services.campana_service import marcar_vistas
from alertas.services.identidad import funcionario_actual


def _error(status, codigo):
    return JsonResponse({"ok": False, "error": codigo}, status=status)


def _leer_corte(request):
    """`corte` del cuerpo JSON como datetime con zona horaria; None si no viene.

    ValueError si el cuerpo no es un objeto JSON, o si `corte` no es una fecha ISO 8601 con zona horaria.
    """
    if not request.body:
        return None
    datos = json.loads(request.body)  # JSONDecodeError y UnicodeDecodeError son ValueError
    if not isinstance(datos, dict):
        raise ValueError("El cuerpo JSON debe ser un objeto.")
    valor = datos.get("corte")
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ValueError("`corte` debe ser texto.")
    corte = parse_datetime(valor)  # None si no tiene forma de fecha ISO; ValueError si la fecha no existe
    if corte is None or timezone.is_naive(corte):
        raise ValueError("`corte` debe ser una fecha ISO 8601 con zona horaria.")
    return corte


@login_not_required
def campana_marcar_vistas(request):
    """POST /alertas/campana/vistas/: el funcionario actual vio las alertas hasta `corte`.

    Cuerpo JSON opcional: {"corte": "2026-12-12T06:00:00.123456+00:00"} (el instante que entregó el servidor al armar
    la página; sin `corte` se usa el momento de la petición). Respuestas, todas JSON:
    - 200 {"ok": true}
    - 405 "metodo_no_permitido" (solo POST), 401 "sin_funcionario", 400 "solicitud_invalida"
    Mismo orden de verificaciones, códigos y CSRF (cabecera X-CSRFToken) que revisar_alerta.
    """
    if request.method != "POST":
        respuesta = _error(405, "metodo_no_permitido")
        respuesta["Allow"] = "POST"
        return respuesta
    funcionario = funcionario_actual(request)
    if funcionario is None:
        return _error(401, "sin_funcionario")
    try:
        corte = _leer_corte(request)
    except ValueError:
        return _error(400, "solicitud_invalida")
    marcar_vistas(funcionario, corte)
    return JsonResponse({"ok": True})
