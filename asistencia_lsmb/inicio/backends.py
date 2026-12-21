import logging
import secrets
from collections.abc import Mapping

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db import transaction

from alertas.models import Cuenta

logger = logging.getLogger(__name__)


def usuario_tiene_acceso(usuario):
    if not usuario or not usuario.is_authenticated:
        return False
    try:
        cuenta = usuario.cuenta
    except (AttributeError, Cuenta.DoesNotExist):
        return False
    return cuenta.activo and cuenta.funcionario.activo


class GoogleAccountBackend(ModelBackend):
    """Autentica claims OIDC solo contra funcionarios con una cuenta habilitada."""

    def authenticate(self, request, google_claims=None, **kwargs):
        if not isinstance(google_claims, Mapping):
            logger.warning("Autenticación Google rechazada: userinfo_ausente")
            return None

        email = str(google_claims.get("email", "")).strip()
        google_sub = str(google_claims.get("sub", "")).strip()
        email_verified = google_claims.get("email_verified")
        if not email or not google_sub:
            logger.warning("Autenticación Google rechazada: claims_de_identidad_incompletos")
            return None
        if email_verified not in (True, "true", "True"):
            logger.warning("Autenticación Google rechazada: correo_no_verificado")
            return None

        with transaction.atomic():
            cuenta = (
                Cuenta.objects.select_for_update(of=("self",))
                .select_related("funcionario", "usuario")
                .filter(
                    funcionario__email__iexact=email,
                    funcionario__activo=True,
                    activo=True,
                )
                .first()
            )
            if cuenta is None:
                logger.warning("Autenticación Google rechazada: cuenta_activa_no_encontrada")
                return None
            if cuenta.google_sub and not secrets.compare_digest(cuenta.google_sub, google_sub):
                logger.warning("Autenticación Google rechazada: identidad_google_no_coincide")
                return None
            if Cuenta.objects.filter(google_sub=google_sub).exclude(pk=cuenta.pk).exists():
                logger.warning("Autenticación Google rechazada: identidad_google_ya_vinculada")
                return None

            usuario = cuenta.usuario
            if usuario is not None and not usuario.is_active:
                logger.warning("Autenticación Google rechazada: usuario_django_inactivo")
                return None
            if usuario is None:
                usuario = self._crear_usuario(cuenta, google_claims)
                cuenta.usuario = usuario

            cuenta.google_sub = google_sub
            cuenta.save(update_fields=("usuario", "google_sub"))
            return usuario

    def get_user(self, user_id):
        usuario = super().get_user(user_id)
        if not usuario_tiene_acceso(usuario):
            return None
        return usuario

    @staticmethod
    def _crear_usuario(cuenta, claims):
        modelo_usuario = get_user_model()
        base_username = f"funcionario-{cuenta.funcionario_id}"
        username = base_username
        while modelo_usuario._default_manager.filter(username=username).exists():
            username = f"{base_username}-{secrets.token_hex(4)}"

        nombre = str(claims.get("given_name", "")).strip()
        apellido = str(claims.get("family_name", "")).strip()
        return modelo_usuario._default_manager.create_user(
            username=username,
            email=cuenta.funcionario.email,
            first_name=nombre[:150],
            last_name=apellido[:150],
            password=None,
        )