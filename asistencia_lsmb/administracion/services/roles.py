"""Roles desde Administración → Accesos: crear, editar y eliminar roles con sus permisos y avisos por correo.

Un rol dice qué permisos tiene una cuenta (`RolPermiso`), qué cursos ve (`alcance`) y a qué niveles de alerta le llega
correo (`EstadoNotificaRol`, o todo lo marcado si `recibe_todos_los_cursos_marcados`). El rol vive en la Cuenta del
funcionario, no en el Funcionario.

Protecciones (todas se prueban):
- El rol «Administrador del sistema» lo mantiene el sistema (asegurar_admin_sistema lo repara en cada arranque): no se
  edita ni se elimina desde aquí.
- Un rol que alguna cuenta usa no se puede eliminar.
- Nadie puede quitarle `gestionar_accesos` al último rol que lo da a una cuenta activa: nadie podría volver a
  administrar los accesos.
"""
from django.db import transaction
from django.db.models import Count

from administracion.permisos import PERMISO_GESTIONAR_ACCESOS
from administracion.services.admin_sistema import ROL_ADMIN
from alertas.models import Cargo, Cuenta, Estado, EstadoNotificaRol, Permiso, Rol, RolPermiso

MENSAJE_ROL_DEL_SISTEMA = (
    f"El rol «{ROL_ADMIN}» lo mantiene el sistema: no se puede modificar ni eliminar."
)


class RolError(Exception):
    """No se puede hacer lo pedido con el rol; el mensaje se muestra tal cual."""


def es_rol_del_sistema(rol):
    return rol.nombre.strip().casefold() == ROL_ADMIN.casefold()


def roles_para_listar():
    """Los roles con sus permisos, sus avisos por correo y cuántas cuentas y cargos los usan, por nombre."""
    return (
        Rol.objects
        .annotate(
            total_cuentas=Count("cuentas", distinct=True),
            total_cargos=Count("cargos_por_defecto", distinct=True),
        )
        .prefetch_related("permisos_asignados__permiso", "estados_notificados__estado")
        .order_by("nombre", "pk")
    )


def permisos_disponibles():
    return Permiso.objects.order_by("nombre", "pk")


def niveles_de_correo():
    """Los niveles de alerta a los que se puede avisar por correo: solo los que emiten alerta (no ideales)."""
    return Estado.objects.filter(es_no_ideal=True).order_by("umbral_minimo", "pk")


def total_cuentas(rol):
    return Cuenta.objects.filter(rol=rol).count()


def datos_iniciales(rol):
    """Los valores del formulario de edición de `rol`."""
    return {
        "nombre": rol.nombre,
        "descripcion": rol.descripcion,
        "alcance": rol.alcance,
        "recibe_todos": rol.recibe_todos_los_cursos_marcados,
        "permisos": list(RolPermiso.objects.filter(rol=rol).values_list("permiso_id", flat=True)),
        "niveles_correo": list(
            EstadoNotificaRol.objects.filter(rol=rol, estado__es_no_ideal=True).values_list("estado_id", flat=True),
        ),
    }


def _cuentas_gestoras_fuera_de(rol):
    """Cuentas activas, de funcionarios activos, que reciben `gestionar_accesos` de un rol distinto de `rol`."""
    return Cuenta.objects.filter(
        activo=True, funcionario__activo=True, rol__permisos_asignados__permiso__codigo=PERMISO_GESTIONAR_ACCESOS,
    ).exclude(rol=rol)


def dejaria_sin_gestores(rol, permisos_ids):
    """True si guardar `rol` con `permisos_ids` le quita `gestionar_accesos` y con eso nadie más podría gestionar.

    Solo cuenta si hoy el rol da el permiso a alguna cuenta activa y el cambio se lo quita.
    """
    if rol is None or rol.pk is None:
        return False
    permiso = Permiso.objects.filter(codigo=PERMISO_GESTIONAR_ACCESOS).first()
    if permiso is None or permiso.pk in set(permisos_ids):
        return False
    da_el_permiso = RolPermiso.objects.filter(rol=rol, permiso=permiso).exists()
    la_usa_alguien_activo = Cuenta.objects.filter(rol=rol, activo=True, funcionario__activo=True).exists()
    if not (da_el_permiso and la_usa_alguien_activo):
        return False
    return not _cuentas_gestoras_fuera_de(rol).exists()


@transaction.atomic
def guardar_rol(rol, *, nombre, descripcion, alcance, recibe_todos, permisos, niveles_correo):
    """Crea el rol (si `rol` es None) o actualiza el existente; deja exactamente esos permisos y niveles de correo.

    `permisos` son objetos Permiso y `niveles_correo` objetos Estado no ideales. Devuelve el rol guardado.
    """
    if rol is not None and es_rol_del_sistema(rol):
        raise RolError(MENSAJE_ROL_DEL_SISTEMA)
    permisos_ids = {permiso.pk for permiso in permisos}
    if dejaria_sin_gestores(rol, permisos_ids):
        raise RolError(
            "No se puede quitar «Gestionar accesos» a este rol: sería el último con ese permiso y nadie podría "
            "volver a administrar los accesos."
        )

    rol = rol or Rol()
    rol.nombre = nombre
    rol.descripcion = descripcion
    rol.alcance = alcance
    rol.recibe_todos_los_cursos_marcados = bool(recibe_todos)
    rol.save()

    actuales = set(RolPermiso.objects.filter(rol=rol).values_list("permiso_id", flat=True))
    RolPermiso.objects.filter(rol=rol, permiso_id__in=actuales - permisos_ids).delete()
    RolPermiso.objects.bulk_create(
        [RolPermiso(rol=rol, permiso_id=permiso) for permiso in sorted(permisos_ids - actuales)]
    )

    niveles_ids = {estado.pk for estado in niveles_correo}
    # Solo los niveles que emiten alerta: los demás no se tocan (Alertas → Configuración los maneja).
    con_aviso = set(
        EstadoNotificaRol.objects.filter(rol=rol, estado__es_no_ideal=True).values_list("estado_id", flat=True)
    )
    EstadoNotificaRol.objects.filter(rol=rol, estado_id__in=con_aviso - niveles_ids).delete()
    EstadoNotificaRol.objects.bulk_create(
        [EstadoNotificaRol(rol=rol, estado_id=estado) for estado in sorted(niveles_ids - con_aviso)]
    )
    return rol


@transaction.atomic
def eliminar_rol(rol):
    """Elimina el rol y devuelve cuántos cargos lo tenían como rol por defecto (quedan sin rol por defecto)."""
    if es_rol_del_sistema(rol):
        raise RolError(MENSAJE_ROL_DEL_SISTEMA)
    cuentas = total_cuentas(rol)
    if cuentas:
        raise RolError(
            f"No se puede eliminar «{rol.nombre}»: {cuentas} {'cuenta lo usa' if cuentas == 1 else 'cuentas lo usan'}. "
            "Cámbiales el rol antes de eliminarlo."
        )
    cargos = Cargo.objects.filter(rol_por_defecto=rol).count()
    rol.delete()
    return cargos
