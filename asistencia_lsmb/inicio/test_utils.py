from django.contrib.auth import get_user_model


def usuario_para_funcionario(funcionario):
    cuenta = funcionario.cuenta
    if cuenta.usuario_id is None:
        modelo_usuario = get_user_model()
        usuario = modelo_usuario.objects.create_user(
            username=f"test-funcionario-{funcionario.pk}",
            email=funcionario.email,
            password=None,
        )
        cuenta.usuario = usuario
        cuenta.save(update_fields=("usuario",))
    return cuenta.usuario


def crear_funcionario_autenticado(
    cliente, rut="88888888-8", email="sesion-de-prueba@example.com", permisos=(),
):
    """Funcionario con cuenta activa y la sesión iniciada en `cliente`.

    Para las pruebas de vistas que no tratan de permisos: el sistema entero exige sesión. El rol no tiene
    permisos salvo los códigos de `permisos` (p. ej. ("cargar_datos",) para usar Administración).
    """
    from alertas.models import Cargo, Cuenta, Funcionario, Permiso, Rol, RolPermiso

    cargo = Cargo.objects.get_or_create(nombre="Cargo de sesión de prueba")[0]
    rol = Rol.objects.create(nombre="Rol de sesión de prueba", alcance=Rol.ALCANCE_TODOS)
    funcionario = Funcionario.objects.create(cargo=cargo, rut=rut, nombre="Sesión de prueba", email=email)
    Cuenta.objects.create(funcionario=funcionario, rol=rol)
    for codigo in permisos:
        permiso, _ = Permiso.objects.get_or_create(codigo=codigo, defaults={"nombre": codigo})
        RolPermiso.objects.create(rol=rol, permiso=permiso)
    autenticar_funcionario(cliente, funcionario)
    return funcionario


def autenticar_funcionario(cliente, funcionario):
    usuario = usuario_para_funcionario(funcionario)
    cliente.force_login(usuario, backend="inicio.backends.GoogleAccountBackend")
    return usuario