"""La cuenta de administración del sistema: siempre existe, está activa y tiene todos los permisos.

Es la cuenta institucional (por defecto asistencia@lsmb.cl, o ADMIN_SISTEMA_EMAIL). El comando
`asegurar_admin_sistema` corre al iniciar el contenedor (entrypoint.sh), tanto en desarrollo como en el servidor, y
deja las cosas así sin tocar nada más:

- Rol "Administrador del sistema": alcance sobre todos los cursos y TODOS los permisos que existan (los futuros se
  agregan solos en el siguiente arranque).
- Funcionario con ese correo (si no existe, se crea con el RUT reservado 1-9) y su Cuenta con ese rol.
- Si alguien la desactiva, le cambia el rol o le quita permisos, el siguiente arranque la repara.

Es una cuenta compartida: lo que haga queda a nombre de "Administrador del sistema". Para el trabajo de todos los
días conviene la cuenta personal de cada funcionario.
"""
from dataclasses import dataclass, field

from django.db import IntegrityError, transaction

from alertas.models import Cargo, Cuenta, Funcionario, Permiso, Rol, RolPermiso

ROL_ADMIN = "Administrador del sistema"
CARGO_ADMIN = "Administrador del sistema"
NOMBRE_ADMIN = "Administrador del sistema"
RUT_ADMIN = "1-9"  # reservado: RUN 1, con su dígito verificador


class AdminSistemaError(Exception):
    """No se pudo crear la cuenta (el RUT reservado ya es de otra persona)."""


@dataclass
class Resultado:
    email: str
    cambios: list = field(default_factory=list)


def _asegurar(email):
    resultado = Resultado(email=email)
    cambios = resultado.cambios

    rol = Rol.objects.filter(nombre__iexact=ROL_ADMIN).first()
    if rol is None:
        rol = Rol.objects.create(
            nombre=ROL_ADMIN, alcance=Rol.ALCANCE_TODOS,
            descripcion="Cuenta institucional del sistema: todos los permisos, sobre todos los cursos.",
        )
        cambios.append("rol creado")
    elif rol.alcance != Rol.ALCANCE_TODOS:
        rol.alcance = Rol.ALCANCE_TODOS
        rol.save(update_fields=("alcance",))
        cambios.append("alcance del rol corregido a todos los cursos")

    asignados = set(RolPermiso.objects.filter(rol=rol).values_list("permiso_id", flat=True))
    for permiso in Permiso.objects.exclude(pk__in=asignados).order_by("codigo"):
        RolPermiso.objects.create(rol=rol, permiso=permiso)
        cambios.append(f"permiso {permiso.codigo} agregado al rol")

    funcionario = Funcionario.objects.filter(email__iexact=email).first()
    if funcionario is None:
        if Funcionario.objects.filter(rut=RUT_ADMIN).exists():
            raise AdminSistemaError(
                f"El RUT reservado {RUT_ADMIN} ya lo usa otro funcionario: no se puede crear la cuenta {email}."
            )
        cargo = Cargo.objects.filter(nombre__iexact=CARGO_ADMIN).first() or Cargo.objects.create(
            nombre=CARGO_ADMIN, rol_por_defecto=rol,
        )
        funcionario = Funcionario.objects.create(cargo=cargo, rut=RUT_ADMIN, nombre=NOMBRE_ADMIN, email=email)
        cambios.append("funcionario creado")
    elif not funcionario.activo:
        funcionario.activo = True
        funcionario.save(update_fields=("activo",))
        cambios.append("funcionario reactivado")

    cuenta = Cuenta.objects.filter(funcionario=funcionario).select_related("usuario").first()
    if cuenta is None:
        Cuenta.objects.create(funcionario=funcionario, rol=rol)
        cambios.append("cuenta creada")
    else:
        campos = []
        if cuenta.rol_id != rol.pk:
            cuenta.rol = rol
            campos.append("rol")
            cambios.append("rol de la cuenta corregido")
        if not cuenta.activo:
            cuenta.activo = True
            campos.append("activo")
            cambios.append("cuenta reactivada")
        if campos:
            cuenta.save(update_fields=campos)
        if cuenta.usuario is not None and not cuenta.usuario.is_active:
            cuenta.usuario.is_active = True
            cuenta.usuario.save(update_fields=("is_active",))
            cambios.append("usuario de la sesión reactivado")
    return resultado


def asegurar_admin_sistema(email):
    """Deja lista la cuenta de administración y devuelve qué tuvo que crear o reparar (vacío si ya estaba bien)."""
    email = str(email).strip().lower()
    if not email:
        raise AdminSistemaError("Falta el correo de la cuenta de administración.")
    # Varios contenedores pueden arrancar a la vez: si otro creó lo mismo primero, se repite una vez.
    for intento in (1, 2):
        try:
            with transaction.atomic():
                return _asegurar(email)
        except IntegrityError:
            if intento == 2:
                raise
