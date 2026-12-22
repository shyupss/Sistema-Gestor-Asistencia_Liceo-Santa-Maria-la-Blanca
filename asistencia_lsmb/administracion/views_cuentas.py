"""Administración → Accesos → Cuentas: lista, alta, cambio de rol y activación de cuentas.

Toda vista exige `gestionar_accesos` (decorador más externo). Las que escriben son POST y «Ver como» las bloquea
(middleware de solo lectura). Quién hace el cambio es siempre la cuenta real de la sesión (no la simulada).
"""
from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from administracion.forms_cuentas import CuentaForm
from administracion.permisos import puede_administrar, requiere_gestionar_accesos
from administracion.services import cuentas as servicio
from alertas.models import Cuenta, Funcionario
from alertas.services.identidad import funcionario_actual, funcionario_real

LARGO_MAXIMO_BUSQUEDA = 100


def _volver(request):
    """A la lista de cuentas, conservando la búsqueda y el filtro con los que se estaba."""
    consulta = {}
    for campo in ("q", "filtro"):
        valor = (request.POST.get(campo) or "").strip()[:LARGO_MAXIMO_BUSQUEDA]
        if valor:
            consulta[campo] = valor
    return redirect(reverse("cuentas") + ("?" + urlencode(consulta) if consulta else ""))


@requiere_gestionar_accesos
def cuentas(request):
    texto = (request.GET.get("q") or "").strip()[:LARGO_MAXIMO_BUSQUEDA]
    filtro = request.GET.get("filtro") or ""
    if filtro not in {valor for valor, _ in servicio.FILTROS}:
        filtro = ""
    real = funcionario_real(request)
    filas = servicio.filas_para_listar(texto, filtro)
    return render(request, "administracion/cuentas.html", {
        "page_title": "Cuentas",
        "filas": filas,
        "texto": texto,
        "filtro": filtro,
        "filtros": servicio.FILTROS,
        "propio_id": real.pk if real is not None else None,
        "hay_filtro": bool(texto or filtro),
        "puede_administrar": puede_administrar(funcionario_actual(request)),
    })


@requiere_gestionar_accesos
def crear_cuenta(request, funcionario_id):
    funcionario = get_object_or_404(Funcionario.objects.select_related("cargo__rol_por_defecto"), pk=funcionario_id)
    if hasattr(funcionario, "cuenta"):
        messages.error(request, f"{funcionario.nombre} ya tiene una cuenta.")
        return redirect("cuentas")
    if not funcionario.activo:
        messages.error(
            request,
            f"{funcionario.nombre} está inactivo: actívalo en la pestaña Funcionarios antes de crearle una cuenta.",
        )
        return redirect("cuentas")
    sugerido = servicio.rol_sugerido(funcionario.cargo)
    form = CuentaForm(
        request.POST if request.method == "POST" else None,
        initial={"rol": sugerido.pk} if sugerido is not None else None,
    )
    if request.method == "POST" and form.is_valid():
        rol = form.cleaned_data["rol"]
        try:
            servicio.crear_cuenta(funcionario, rol)
        except servicio.CuentaError as error:
            messages.error(request, str(error))
        else:
            messages.success(
                request,
                f"Cuenta creada para {funcionario.nombre} con el rol «{rol.nombre}». "
                f"Entrará con Google usando {funcionario.email}.",
            )
            return redirect("cuentas")
    return render(request, "administracion/cuenta_form.html", {
        "page_title": "Nueva cuenta",
        "form": form,
        "funcionario": funcionario,
        "cuenta": None,
        "rol_sugerido": sugerido,
        "boton": "Crear cuenta",
    })


@requiere_gestionar_accesos
def cambiar_rol_cuenta(request, cuenta_id):
    cuenta = get_object_or_404(Cuenta.objects.select_related("funcionario__cargo", "rol"), pk=cuenta_id)
    if servicio.es_cuenta_del_sistema(cuenta):
        messages.error(request, servicio.MENSAJE_CUENTA_DEL_SISTEMA)
        return redirect("cuentas")
    form = CuentaForm(request.POST if request.method == "POST" else None, initial={"rol": cuenta.rol_id})
    if request.method == "POST" and form.is_valid():
        rol = form.cleaned_data["rol"]
        try:
            cambio = servicio.cambiar_rol(cuenta, rol, por=funcionario_real(request))
        except servicio.CuentaError as error:
            messages.error(request, str(error))
        else:
            if cambio:
                messages.success(request, f"{cuenta.funcionario.nombre} ahora tiene el rol «{rol.nombre}».")
            else:
                messages.success(request, f"{cuenta.funcionario.nombre} ya tenía el rol «{rol.nombre}»: no hubo cambios.")
            return redirect("cuentas")
    return render(request, "administracion/cuenta_form.html", {
        "page_title": "Cambiar rol",
        "form": form,
        "funcionario": cuenta.funcionario,
        "cuenta": cuenta,
        "rol_sugerido": None,
        "boton": "Guardar rol",
    })


def _cambiar_activo(request, cuenta_id, activa):
    cuenta = get_object_or_404(Cuenta.objects.select_related("funcionario", "rol"), pk=cuenta_id)
    nombre = cuenta.funcionario.nombre
    try:
        cambio = servicio.cambiar_activo(cuenta, activa, por=funcionario_real(request))
    except servicio.CuentaError as error:
        messages.error(request, str(error))
    else:
        if not cambio:
            messages.success(request, f"La cuenta de {nombre} ya estaba {'activa' if activa else 'desactivada'}.")
        elif activa:
            messages.success(request, f"Cuenta de {nombre} activada: puede volver a entrar.")
        else:
            messages.success(request, f"Cuenta de {nombre} desactivada: ya no puede entrar al sistema.")
    return _volver(request)


@requiere_gestionar_accesos
@require_POST
def activar_cuenta(request, cuenta_id):
    return _cambiar_activo(request, cuenta_id, True)


@requiere_gestionar_accesos
@require_POST
def desactivar_cuenta(request, cuenta_id):
    return _cambiar_activo(request, cuenta_id, False)
