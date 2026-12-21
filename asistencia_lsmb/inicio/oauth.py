from authlib.integrations.django_client import OAuth
from django.conf import settings


class OAuthNoConfigurado(RuntimeError):
    pass


def cliente_google():
    if not settings.GOOGLE_OAUTH_CLIENT_ID or not settings.GOOGLE_OAUTH_CLIENT_SECRET:
        raise OAuthNoConfigurado("Falta configurar las credenciales OAuth de Google.")

    oauth = OAuth()
    oauth.register(
        name="google",
        client_id=settings.GOOGLE_OAUTH_CLIENT_ID,
        client_secret=settings.GOOGLE_OAUTH_CLIENT_SECRET,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )
    return oauth.google