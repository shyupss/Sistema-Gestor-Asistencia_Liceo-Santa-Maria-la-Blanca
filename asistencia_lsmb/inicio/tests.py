from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.http import HttpResponseRedirect
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from alertas.models import Cargo, Cuenta, Funcionario, Rol
from inicio.backends import GoogleAccountBackend


@override_settings(DEBUG=True)
class LoginTests(TestCase):
	def setUp(self):
		self.cargo = Cargo.objects.create(nombre="Inspectoría")
		self.rol = Rol.objects.create(nombre="Inspector")
		self.funcionario = Funcionario.objects.create(
			cargo=self.cargo,
			rut="12345678-9",
			nombre="Ana López",
			email="ana@liceo.cl",
		)
		self.cuenta = Cuenta.objects.create(funcionario=self.funcionario, rol=self.rol)
		self.claims = {
			"email": self.funcionario.email,
			"email_verified": True,
			"sub": "google-sub-ana",
			"given_name": "Ana",
			"family_name": "López",
		}

	def _login_google(self, destino="/cursos/"):
		cliente_oauth = Mock()
		cliente_oauth.authorize_redirect.return_value = HttpResponseRedirect(
			"https://accounts.google.com/o/oauth2/v2/auth"
		)
		with patch("inicio.views.cliente_google", return_value=cliente_oauth):
			respuesta = self.client.post(reverse("google_login"), {"next": destino})
		return respuesta, cliente_oauth

	def test_pagina_login_expone_accion_google(self):
		respuesta = self.client.get(reverse("login"))

		self.assertEqual(respuesta.status_code, 200)
		self.assertContains(respuesta, reverse("google_login"))

	def test_vistas_del_sistema_redirigen_al_login_con_next(self):
		respuesta = self.client.get(reverse("reportes"))

		self.assertEqual(respuesta.status_code, 302)
		self.assertEqual(respuesta.url, "/?next=/reportes/")

	def test_admin_conserva_su_login_integrado(self):
		respuesta = self.client.get("/admin/login/")

		self.assertEqual(respuesta.status_code, 200)

	def test_usuario_django_sin_cuenta_no_accede_a_la_aplicacion(self):
		usuario = get_user_model().objects.create_user(username="usuario-sin-cuenta")
		self.client.force_login(usuario, backend="django.contrib.auth.backends.ModelBackend")

		respuesta = self.client.get(reverse("reportes"), follow=True)

		self.assertEqual(respuesta.status_code, 200)
		self.assertContains(respuesta, "Iniciar sesión")
		self.assertNotIn("_auth_user_id", self.client.session)

	def test_cuenta_desactivada_cierra_sesion_y_vuelve_al_login(self):
		usuario = GoogleAccountBackend().authenticate(None, google_claims=self.claims)
		self.client.force_login(usuario, backend="inicio.backends.GoogleAccountBackend")
		self.cuenta.activo = False
		self.cuenta.save(update_fields=("activo",))

		respuesta = self.client.get(reverse("reportes"), follow=True)

		self.assertEqual(respuesta.status_code, 200)
		self.assertContains(respuesta, "Iniciar sesión")
		self.assertNotIn("_auth_user_id", self.client.session)

	def test_inicio_google_es_post_y_usa_pkce(self):
		respuesta, cliente_oauth = self._login_google()

		self.assertEqual(respuesta.status_code, 302)
		self.assertEqual(
			respuesta.url,
			"https://accounts.google.com/o/oauth2/v2/auth",
		)
		kwargs = cliente_oauth.authorize_redirect.call_args.kwargs
		self.assertEqual(kwargs["prompt"], "select_account")
		self.assertEqual(len(kwargs["code_verifier"]), 86)
		self.assertEqual(
			cliente_oauth.authorize_redirect.call_args.args[1],
			"http://testserver/oauth/google/callback/",
		)

	def test_callback_vincula_usuario_y_redirige_a_next_local(self):
		self._login_google("/reportes/")
		cliente_oauth = Mock()
		cliente_oauth.authorize_access_token.return_value = {"userinfo": self.claims}
		with patch("inicio.views.cliente_google", return_value=cliente_oauth):
			respuesta = self.client.get(reverse("google_callback"), {"code": "code", "state": "state"})

		self.assertEqual(respuesta.status_code, 302)
		self.assertEqual(respuesta.url, "/reportes/")
		self.cuenta.refresh_from_db()
		self.assertEqual(self.cuenta.google_sub, "google-sub-ana")
		self.assertEqual(self.cuenta.usuario.email, self.funcionario.email)
		self.assertTrue(self.client.session.get("_auth_user_id"))

	def test_reingreso_despues_de_logout_acepta_la_misma_identidad(self):
		for _ in range(2):
			self._login_google()
			cliente_oauth = Mock()
			cliente_oauth.authorize_access_token.return_value = {"userinfo": self.claims}
			with patch("inicio.views.cliente_google", return_value=cliente_oauth):
				respuesta = self.client.get(reverse("google_callback"), {"code": "code", "state": "state"})
			self.assertEqual(respuesta.status_code, 302)
			self.assertTrue(self.client.session.get("_auth_user_id"))
			if _ == 0:
				self.client.post(reverse("logout"))

		self.cuenta.refresh_from_db()
		self.assertEqual(self.cuenta.google_sub, "google-sub-ana")
		self.assertIsNotNone(self.cuenta.usuario_id)

	def test_next_externo_se_descarta(self):
		self._login_google("https://sitio-malicioso.example/")
		cliente_oauth = Mock()
		cliente_oauth.authorize_access_token.return_value = {"userinfo": self.claims}
		with patch("inicio.views.cliente_google", return_value=cliente_oauth):
			respuesta = self.client.get(reverse("google_callback"), {"code": "code", "state": "state"})

		self.assertEqual(respuesta.status_code, 302)
		self.assertEqual(respuesta.url, reverse("monitoreo"))

	def test_correo_no_verificado_o_no_autorizado_no_crea_usuario(self):
		backend = GoogleAccountBackend()

		self.assertIsNone(backend.authenticate(None, google_claims={**self.claims, "email_verified": False}))
		self.assertIsNone(backend.authenticate(None, google_claims={**self.claims, "email": "otro@liceo.cl"}))
		self.assertEqual(get_user_model().objects.count(), 0)
		self.assertIsNone(self.cuenta.google_sub)

	def test_cuenta_inactiva_no_autentica(self):
		self.cuenta.activo = False
		self.cuenta.save(update_fields=("activo",))

		self.assertIsNone(GoogleAccountBackend().authenticate(None, google_claims=self.claims))

	def test_cuenta_vinculada_no_acepta_otro_google_sub(self):
		backend = GoogleAccountBackend()
		usuario = backend.authenticate(None, google_claims=self.claims)

		self.assertIsNotNone(usuario)
		self.assertIsNone(
			backend.authenticate(None, google_claims={**self.claims, "sub": "otro-sub"})
		)

	def test_logout_es_post_y_cierra_la_sesion(self):
		usuario = GoogleAccountBackend().authenticate(None, google_claims=self.claims)
		self.client.force_login(usuario, backend="inicio.backends.GoogleAccountBackend")

		respuesta = self.client.post(reverse("logout"))

		self.assertRedirects(respuesta, reverse("login"), fetch_redirect_response=False)
		self.assertNotIn("_auth_user_id", self.client.session)

	def test_post_google_rechaza_csrf_ausente(self):
		cliente = Client(enforce_csrf_checks=True)

		self.assertEqual(cliente.post(reverse("google_login")).status_code, 403)
