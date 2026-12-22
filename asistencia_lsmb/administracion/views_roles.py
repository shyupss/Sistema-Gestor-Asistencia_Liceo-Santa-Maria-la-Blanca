"""Administración → Accesos → Roles: lista, alta, edición y eliminación de roles.

Toda vista exige `gestionar_accesos` (decorador más externo), que es distinto de `cargar_datos`. Las que escriben
son POST y «Ver como» las bloquea (middleware de solo lectura).
"""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from administracion.forms_roles import RolForm
from administracion.permisos import requiere_gestionar_accesos
from administracion.services import roles as servicio
from alertas.models import Rol


def _marcados(form, campo):
    """Ids marcados (como texto) de un campo de casillas, ya sea lo enviado o lo inicial."""
    valor = form[campo].value() or []
    return {str(pk) for pk in valor}


def _formulario(request, form, rol, titulo):
    return render(request, "administracion/rol_form.html", {
        "page_title": titulo,
        "form": form,
        "rol": rol,
        "permisos": servicio.permisos_disponibles(),
        "niveles": servicio.niveles_de_correo(),
        "permisos_marcados": _marcados(form, "permisos"),
        "niveles_marcados": _marcados(form, "niveles_correo"),
        "alcance_marcado": form["alcance"].value(),
        "alcances": Rol.ALCANCES,
        "total_cuentas": servicio.total_cuentas(rol) if rol is not None else 0,
    })


@requiere_gestionar_accesos
def accesos(request):
    roles = list(servicio.roles_para_listar())
    for rol in roles:
        rol.del_sistema = servicio.es_rol_del_sistema(rol)
        rol.nombres_permisos = sorted(asignado.permiso.nombre for asignado in rol.permisos_asignados.all())
        rol.nombres_niveles = [
            aviso.estado.nombre
            for aviso in sorted(rol.estados_notificados.all(), key=lambda aviso: aviso.estado.umbral_minimo)
            if aviso.estado.es_no_ideal
        ]
    return render(request, "administracion/accesos.html", {"page_title": "Accesos", "roles": roles})


@requiere_gestionar_accesos
def crear_rol(request):
    form = RolForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            rol = servicio.guardar_rol(None, **form.datos_para_guardar())
        except servicio.RolError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"Rol «{rol.nombre}» creado.")
            return redirect("accesos")
    return _formulario(request, form, None, "Nuevo rol")


@requiere_gestionar_accesos
def editar_rol(request, rol_id):
    rol = get_object_or_404(Rol, pk=rol_id)
    if servicio.es_rol_del_sistema(rol):
        messages.error(request, servicio.MENSAJE_ROL_DEL_SISTEMA)
        return redirect("accesos")
    form = RolForm(request.POST if request.method == "POST" else None, rol=rol)
    if request.method == "POST" and form.is_valid():
        try:
            rol = servicio.guardar_rol(rol, **form.datos_para_guardar())
        except servicio.RolError as error:
            messages.error(request, str(error))
        else:
            cuentas = servicio.total_cuentas(rol)
            aviso = f" Los cambios ya aplican a {cuentas} {'cuenta' if cuentas == 1 else 'cuentas'}." if cuentas else ""
            messages.success(request, f"Rol «{rol.nombre}» actualizado.{aviso}")
            return redirect("accesos")
    return _formulario(request, form, rol, f"Editar rol: {rol.nombre}")


@requiere_gestionar_accesos
@require_POST
def eliminar_rol(request, rol_id):
    rol = get_object_or_404(Rol, pk=rol_id)
    nombre = rol.nombre
    try:
        cargos = servicio.eliminar_rol(rol)
    except servicio.RolError as error:
        messages.error(request, str(error))
    else:
        aviso = ""
        if cargos:
            aviso = f" {cargos} {'cargo quedó' if cargos == 1 else 'cargos quedaron'} sin rol por defecto."
        messages.success(request, f"Rol «{nombre}» eliminado.{aviso}")
    return redirect("accesos")
