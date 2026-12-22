"""Cuentas desde Administración → Accesos → Cuentas: crear la cuenta de un funcionario, cambiarle el rol y activarla o
desactivarla.

La Cuenta es lo que deja entrar a una persona (con Google, usando el correo de su Funcionario) y lleva su rol: el rol
vive en la Cuenta, no en el Funcionario. Sin cuenta activa, de un funcionario activo, no se entra.

Protecciones (todas se prueban):
- La cuenta de administración del sistema (rol «Administrador del sistema» o RUT reservado) la mantiene el sistema
  (asegurar_admin_sistema la repara en cada arranque): no se cambia ni se desactiva desde aquí. Tampoco se le puede
  dar ese rol a otra cuenta: da todos los permisos, y para eso están los roles normales.
- Nadie cambia su propio rol ni desactiva su propia cuenta: se lo pide a otra persona con acceso a Accesos.
- No se deja al sistema sin ninguna cuenta activa con `gestionar_accesos`.
- Solo un funcionario activo puede tener cuenta activa; un funcionario no tiene más de una cuenta.
"""
from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.db.models import Q

from administracion.permisos import PERMISO_GESTIONAR_ACCESOS
from administracion.services.admin_sistema import RUT_ADMIN
from administracion.services.roles import es_rol_del_sistema
from alertas.models import Cuenta, Funcionario, Rol, RolPermiso

MENSAJE_CUENTA_DEL_SISTEMA = (
    "La cuenta de administración del sistema la mantiene el sistema: no se puede modificar ni desactivar."
)
MENSAJE_ROL_RESERVADO = (
    "El rol «Administrador del sistema» es solo de la cuenta de administración del sistema. "
    "Para dar acceso a otra persona, crea un rol con los permisos que necesite."
)
MENSAJE_CUENTA_PROPIA = (
    "No puedes cambiar tu propio rol ni desactivar tu propia cuenta: pídeselo a otra persona con acceso a Accesos."
)
MENSAJE_ULTIMO_GESTOR = (
    "No se puede hacer: es la última cuenta activa con «Gestionar accesos» y nadie podría volver a administrar los accesos."
)

FILTROS = (
    ("", "Todos"),
    ("con_cuenta", "Con cuenta"),
    ("sin_cuenta", "Sin cuenta"),
    ("desactivadas", "Cuentas desactivadas"),
)


class CuentaError(Exception):
    """No se puede hacer lo pedido con la cuenta; el mensaje se muestra tal cual."""


def funcionario_del_sistema(funcionario):
    """True si el funcionario es el de la cuenta de administración del sistema."""
    if funcionario.rut == RUT_ADMIN:
        return True
    cuenta = Cuenta.objects.filter(funcionario=funcionario).select_related("rol").first()
    return cuenta is not None and es_rol_del_sistema(cuenta.rol)


def es_cuenta_del_sistema(cuenta):
    return es_rol_del_sistema(cuenta.rol) or cuenta.funcionario.rut == RUT_ADMIN


def roles_asignables():
    """Los roles que se pueden dar a una cuenta: todos menos «Administrador del sistema», por nombre."""
    reservados = [rol.pk for rol in Rol.objects.all() if es_rol_del_sistema(rol)]
    return Rol.objects.exclude(pk__in=reservados).order_by("nombre", "pk")


def rol_sugerido(cargo):
    """El rol por defecto del cargo si se le puede dar a una cuenta; si no, None."""
    rol = cargo.rol_por_defecto
    if rol is None or es_rol_del_sistema(rol):
        return None
    return rol


def _da_gestionar_accesos(rol):
    return RolPermiso.objects.filter(rol=rol, permiso__codigo=PERMISO_GESTIONAR_ACCESOS).exists()


def _es_gestora_efectiva(cuenta):
    return cuenta.activo and cuenta.funcionario.activo and _da_gestionar_accesos(cuenta.rol)


def _hay_otra_gestora(cuenta):
    return (
        Cuenta.objects
        .filter(
            activo=True, funcionario__activo=True,
            rol__permisos_asignados__permiso__codigo=PERMISO_GESTIONAR_ACCESOS,
        )
        .exclude(pk=cuenta.pk)
        .exists()
    )


def _proteger_ultima_gestora(cuenta, *, rol, activa):
    """Falla si dejar la cuenta con `rol` y `activa` deja al sistema sin cuentas con «Gestionar accesos»."""
    if not _es_gestora_efectiva(cuenta):
        return
    if activa and _da_gestionar_accesos(rol):
        return
    if not _hay_otra_gestora(cuenta):
        raise CuentaError(MENSAJE_ULTIMO_GESTOR)


def proteger_desactivar_funcionario(funcionario):
    """Falla si desactivar al funcionario deja al sistema sin cuentas activas con «Gestionar accesos»."""
    cuenta = Cuenta.objects.filter(funcionario=funcionario).select_related("rol", "funcionario").first()
    if cuenta is not None:
        _proteger_ultima_gestora(cuenta, rol=cuenta.rol, activa=False)


def _validar_cambio(cuenta, por):
    if es_cuenta_del_sistema(cuenta):
        raise CuentaError(MENSAJE_CUENTA_DEL_SISTEMA)
    if por is not None and cuenta.funcionario_id == por.pk:
        raise CuentaError(MENSAJE_CUENTA_PROPIA)


@transaction.atomic
def crear_cuenta(funcionario, rol):
    """Crea la cuenta del funcionario con ese rol. Devuelve la cuenta."""
    if funcionario.rut == RUT_ADMIN:
        raise CuentaError(MENSAJE_CUENTA_DEL_SISTEMA)
    if es_rol_del_sistema(rol):
        raise CuentaError(MENSAJE_ROL_RESERVADO)
    if not funcionario.activo:
        raise CuentaError(
            f"{funcionario.nombre} está inactivo: actívalo en la pestaña Funcionarios antes de crearle una cuenta."
        )
    if Cuenta.objects.filter(funcionario=funcionario).exists():
        raise CuentaError(f"{funcionario.nombre} ya tiene una cuenta.")
    try:
        with transaction.atomic():
            return Cuenta.objects.create(funcionario=funcionario, rol=rol)
    except IntegrityError:
        raise CuentaError(f"{funcionario.nombre} ya tiene una cuenta.") from None


@transaction.atomic
def cambiar_rol(cuenta, rol, *, por=None):
    """Le da otro rol a la cuenta. Devuelve False si ya lo tenía. `por` es el funcionario que lo hace."""
    _validar_cambio(cuenta, por)
    if es_rol_del_sistema(rol):
        raise CuentaError(MENSAJE_ROL_RESERVADO)
    if cuenta.rol_id == rol.pk:
        return False
    _proteger_ultima_gestora(cuenta, rol=rol, activa=cuenta.activo)
    cuenta.rol = rol
    cuenta.save(update_fields=("rol",))
    return True


@transaction.atomic
def cambiar_activo(cuenta, activa, *, por=None):
    """Activa o desactiva la cuenta. Devuelve False si ya estaba así. `por` es el funcionario que lo hace."""
    _validar_cambio(cuenta, por)
    if cuenta.activo == activa:
        return False
    if activa:
        if not cuenta.funcionario.activo:
            raise CuentaError(
                f"{cuenta.funcionario.nombre} está inactivo: actívalo en la pestaña Funcionarios antes de activar su cuenta."
            )
    else:
        _proteger_ultima_gestora(cuenta, rol=cuenta.rol, activa=False)
    cuenta.activo = activa
    cuenta.save(update_fields=("activo",))
    return True


@dataclass(frozen=True)
class FilaCuenta:
    funcionario: Funcionario
    cuenta: Cuenta | None
    del_sistema: bool

    @property
    def ultimo_ingreso(self):
        usuario = self.cuenta.usuario if self.cuenta is not None else None
        return usuario.last_login if usuario is not None else None


def filas_para_listar(texto="", filtro=""):
    """Todos los funcionarios con su cuenta (si tienen), por nombre; se pueden acotar por texto y por filtro."""
    funcionarios = Funcionario.objects.select_related("cargo", "cuenta__rol", "cuenta__usuario").order_by("nombre", "pk")
    texto = " ".join((texto or "").split())
    if texto:
        funcionarios = funcionarios.filter(
            Q(nombre__icontains=texto) | Q(rut__icontains=texto) | Q(email__icontains=texto)
            | Q(cargo__nombre__icontains=texto) | Q(cuenta__rol__nombre__icontains=texto)
        )
    if filtro == "con_cuenta":
        funcionarios = funcionarios.filter(cuenta__isnull=False)
    elif filtro == "sin_cuenta":
        funcionarios = funcionarios.filter(cuenta__isnull=True)
    elif filtro == "desactivadas":
        funcionarios = funcionarios.filter(cuenta__activo=False)
    filas = []
    for funcionario in funcionarios:
        cuenta = getattr(funcionario, "cuenta", None)
        del_sistema = funcionario.rut == RUT_ADMIN or (cuenta is not None and es_rol_del_sistema(cuenta.rol))
        filas.append(FilaCuenta(funcionario=funcionario, cuenta=cuenta, del_sistema=del_sistema))
    return filas
