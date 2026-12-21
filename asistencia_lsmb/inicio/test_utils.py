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


def autenticar_funcionario(cliente, funcionario):
    usuario = usuario_para_funcionario(funcionario)
    cliente.force_login(usuario, backend="inicio.backends.GoogleAccountBackend")
    return usuario