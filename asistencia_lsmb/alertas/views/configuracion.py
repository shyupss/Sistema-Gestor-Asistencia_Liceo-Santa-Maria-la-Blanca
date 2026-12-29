"""Página de configuración de alertas (H15) y su guardado.

GET  /alertas/configuracion             la página, con la configuración real en `datos_config`.
POST /alertas/configuracion/guardar/    guarda toda la configuración; el contrato está en
                                        claude/CONTRATO_ALERTAS_CONFIG.md y la lógica en
                                        alertas/services/configuracion_service.py.

Los dos exigen el permiso "configurar_umbrales". El funcionario sale de la sesión del login (ver
alertas/services/identidad.py). La página, como el resto del sistema, redirige al login si no hay sesión; el guardado
está marcado con @login_not_required para responder 401 en JSON (como la revisión de alertas y la campana) en vez de
redirigir, porque lo llama un fetch.
"""
import json

from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.csrf import ensure_csrf_cookie

from alertas.services.configuracion_service import (
    ConfigInvalida,
    NivelEnUso,
    datos_config,
    guardar_config,
    puede_configurar,
)
from alertas.models import Rol
from alertas.services.alertas_service import PERMISO_REVISAR_ALERTAS
from alertas.services.identidad import funcionario_actual


def _roles_que_reciben_todo():
    """Nombres de los roles que reciben todas las alertas aunque no estén en «Notificar a» de ningún nivel."""
    return list(
        Rol.objects.filter(
            recibe_todos_los_cursos_marcados=True, permisos_asignados__permiso__codigo=PERMISO_REVISAR_ALERTAS,
        ).order_by("nombre").values_list("nombre", flat=True)
    )


@ensure_csrf_cookie
def pagina_configuracion(request):
    # La página no tiene <form> ni {% csrf_token %}: el guardado lee la cookie csrftoken, así que hay que sembrarla.
    if not puede_configurar(funcionario_actual(request)):
        return HttpResponse(
            "No tienes permiso para ver esta configuración.", status=403, content_type="text/plain; charset=utf-8",
        )
    contexto = {
        "page_title": "Configuración de alertas",
        "volver_url": reverse("alertas"),
        "volver_label": "alertas",
        "nav_activa": "alertas",  # resalta "Alertas" en la navbar (ver navbar-*-button.html)
        "datos_config": datos_config(),
        "roles_que_reciben_todo": _roles_que_reciben_todo(),
    }
    return render(request, "alertas/configuracion.html", contexto)


def _error(status, codigo, **extra):
    return JsonResponse({"ok": False, "error": codigo, **extra}, status=status)


def _leer_config(request):
    """El cuerpo JSON de la petición, que debe ser un objeto; ValueError si no lo es o viene mal formado."""
    if request.content_type != "application/json":
        raise ValueError("El cuerpo debe ser application/json.")
    datos = json.loads(request.body)  # JSONDecodeError y UnicodeDecodeError son ValueError
    if not isinstance(datos, dict):
        raise ValueError("El cuerpo JSON debe ser un objeto.")
    return datos


@login_not_required
def guardar_configuracion(request):
    """POST /alertas/configuracion/guardar/: guarda la configuración completa (la misma forma que `config`).

    Todas las respuestas son JSON:
    - 200 {"ok": true, "config": {...}}  la configuración tal como quedó guardada (con los ids reales)
    - 405 "metodo_no_permitido" (solo POST), 401 "sin_funcionario", 403 "sin_permiso"
    - 400 "solicitud_invalida" (no es JSON, está mal formado o no es un objeto)
    - 400 "datos_invalidos" con "detalle": {"campo", "mensaje"}
    - 409 "nivel_en_uso" con "detalle": {"niveles": [{"id", "nombre"}]}
    Las verificaciones van en ese orden: método, funcionario, permiso, cuerpo, validación y guardado.

    CSRF: el middleware está activo, así que el fetch debe enviar la cabecera X-CSRFToken (cookie csrftoken).
    """
    if request.method != "POST":
        respuesta = _error(405, "metodo_no_permitido")
        respuesta["Allow"] = "POST"
        return respuesta
    funcionario = funcionario_actual(request)
    if funcionario is None:
        return _error(401, "sin_funcionario")
    if not puede_configurar(funcionario):
        return _error(403, "sin_permiso")
    try:
        datos = _leer_config(request)
    except ValueError:
        return _error(400, "solicitud_invalida")
    try:
        config = guardar_config(datos)
    except ConfigInvalida as exc:
        return _error(400, "datos_invalidos", detalle={"campo": exc.campo, "mensaje": exc.mensaje})
    except NivelEnUso as exc:
        return _error(409, "nivel_en_uso", detalle={"niveles": exc.niveles})
    return JsonResponse({"ok": True, "config": config})
