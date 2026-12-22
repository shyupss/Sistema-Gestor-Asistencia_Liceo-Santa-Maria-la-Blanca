"""«Ver como»: elegir un rol (y sus cursos) para ver el sistema como lo vería, y salir de la simulación.

Quién puede usarlo se decide con la cuenta REAL (alertas/services/identidad.py), no con la simulada: así siempre se
puede cambiar de rol o salir. Salir no pide permiso.
"""
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST

from academico.models import Curso
from alertas.models import Rol
from alertas.queries.periodo_queries import periodo_actual
from alertas.services import ver_como
from alertas.services.identidad import puede_ver_como, simulacion_de


def _enteros(valores):
    return [int(valor) for valor in valores if str(valor).isdigit()]


@require_http_methods(["GET", "POST"])
def pagina_ver_como(request):
    if not puede_ver_como(request):
        return HttpResponse(
            "No tienes permiso para usar «Ver como».", status=403, content_type="text/plain; charset=utf-8",
        )
    periodo = periodo_actual()
    cursos = Curso.objects.filter(periodo=periodo).order_by("nivel", "grupo") if periodo else Curso.objects.none()
    roles = Rol.objects.order_by("nombre")
    error = None

    if request.method == "POST":
        rol = roles.filter(pk__in=_enteros([request.POST.get("rol", "")])).first()
        if rol is None:
            error = "Elige un rol."
        else:
            elegidos = Curso.objects.none()
            if rol.alcance == Rol.ALCANCE_SELECCIONADOS:
                elegidos = cursos.filter(pk__in=_enteros(request.POST.getlist("cursos")))
            ver_como.activar(request, rol, elegidos)
            return redirect("monitoreo")

    simulado = simulacion_de(request)
    rol_elegido = simulado.rol if simulado else None
    if request.method == "POST" and error:
        rol_elegido = None
    contexto = {
        "roles": roles,
        "cursos": cursos,
        "rol_elegido_id": rol_elegido.pk if rol_elegido else None,
        "alcance_inicial": rol_elegido.alcance if rol_elegido else "",
        "cursos_elegidos_ids": sorted(simulado.curso_ids) if simulado else [],
        "sin_periodo": periodo is None,
        "simulado": simulado,
        "error": error,
        "ALCANCE_SELECCIONADOS": Rol.ALCANCE_SELECCIONADOS,
    }
    return render(request, "alertas/ver_como.html", contexto, status=400 if error else 200)


@require_POST
def salir_ver_como(request):
    ver_como.desactivar(request)
    destino = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(
        destino, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        destino = reverse("monitoreo")
    return redirect(destino)
