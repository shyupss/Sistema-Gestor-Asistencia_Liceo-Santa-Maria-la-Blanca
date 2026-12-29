"""Carga del personal desde el navegador: informe previo, confirmación firmada y permisos."""
import html
import re
import time
from io import BytesIO, StringIO
from unittest.mock import patch

import openpyxl
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from administracion.services import personal_web
from administracion.services.accesos import AccesosError, FilaPersonal, leer_planilla
from administracion.test_accesos import ENCABEZADO, PERSONAS
from alertas.models import Cargo, Cuenta, Estado, Funcionario, Rol
from inicio.test_utils import crear_funcionario_autenticado

TAB = "/administracion/?tab=personal"


def xlsx(filas, encabezado=ENCABEZADO):
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.append(encabezado)
    for fila in filas:
        hoja.append(list(fila))
    contenido = BytesIO()
    libro.save(contenido)
    return contenido.getvalue()


def subida(contenido, nombre="personal.xlsx"):
    return SimpleUploadedFile(nombre, contenido, content_type="application/octet-stream")


def personas(*claves):
    return [PERSONAS[clave] for clave in claves]


def mensajes(respuesta):
    return [str(m) for m in get_messages(respuesta.wsgi_request)]


def token_de(respuesta):
    encontrado = re.search(r'name="datos" value="([^"]+)"', respuesta.content.decode())
    assert encontrado, "la respuesta no trae el formulario de confirmación"
    return html.unescape(encontrado.group(1))


def totales():
    return (Funcionario.objects.count(), Cuenta.objects.count(), Cargo.objects.count(), Rol.objects.count())


class BasePersonal(TestCase):
    def setUp(self):
        if not Estado.objects.exists():
            call_command("sembrar_estados", stdout=StringIO())
        self.sesion = crear_funcionario_autenticado(self.client, permisos=("cargar_datos",))
        self.usuario_id = self.sesion.cuenta.usuario_id

    def revisar(self, *claves, **kwargs):
        contenido = kwargs.pop("contenido", None) or xlsx(personas(*claves))
        return self.client.post(reverse("revisar_personal"), {"archivo": subida(contenido, **kwargs)})

    def confirmar(self, token):
        return self.client.post(reverse("confirmar_personal"), {"datos": token})


class PestanaTests(BasePersonal):
    def test_la_pestana_esta_en_administracion(self):
        respuesta = self.client.get(reverse("administracion"))
        self.assertContains(respuesta, "Cargar personal desde Excel")
        self.assertContains(respuesta, f'action="{reverse("revisar_personal")}"')

    def test_el_enlace_con_tab_personal_abre_esa_pestana(self):
        respuesta = self.client.get(reverse("administracion") + "?tab=personal")
        self.assertContains(respuesta, "tab: 'personal'")

    def test_acepta_arrastrar_el_archivo_y_ofrece_la_plantilla(self):
        html_pestana = self.client.get(reverse("administracion")).content.decode()
        self.assertIn("$refs.selectorPersonal.files = $event.dataTransfer.files", html_pestana)
        self.assertIn('x-ref="selectorPersonal"', html_pestana)
        self.assertIn(reverse("descargar_plantilla_carga", args=["personal"]), html_pestana)

    def test_la_plantilla_descargada_se_puede_subir_tal_cual(self):
        plantilla = self.client.get(reverse("descargar_plantilla_carga", args=["personal"]))
        self.assertIn("plantilla_personal.xlsx", plantilla["Content-Disposition"])
        hoja = openpyxl.load_workbook(BytesIO(plantilla.content)).active
        comentarios = {celda.value: celda.comment.text for celda in hoja[1]}
        self.assertEqual({c for c, texto in comentarios.items() if "opcional" in texto}, {"Materno"})
        respuesta = self.revisar(contenido=plantilla.content)
        self.assertEqual(respuesta.status_code, 200)
        token_de(respuesta)  # sin problemas: el informe ofrece confirmar

    def test_sin_el_parametro_abre_matriculas(self):
        respuesta = self.client.get(reverse("administracion"))
        self.assertContains(respuesta, "tab: 'matriculas'")


class RevisarTests(BasePersonal):
    def test_informe_de_una_planilla_valida(self):
        antes = totales()
        respuesta = self.revisar("rector", "inspectora", "docente")
        self.assertEqual(respuesta.status_code, 200)
        self.assertTemplateUsed(respuesta, "administracion/personal_informe.html")
        resultado = respuesta.context["resultado"]
        self.assertEqual((resultado.leidas, resultado.funcionarios_nuevos, resultado.cuentas_nuevas), (3, 3, 3))
        self.assertEqual(resultado.problemas, [])
        self.assertTrue(respuesta.context["puede_confirmar"])
        self.assertContains(respuesta, "Vista previa: todavía no se guardó nada")
        self.assertContains(respuesta, "Confirmar y crear 3 cuentas")
        self.assertEqual(totales(), antes, "la vista previa no debe guardar nada")

    def test_el_informe_muestra_funcion_cargo_y_rol_pero_no_datos_personales(self):
        respuesta = self.revisar("rector", "docente")
        self.assertContains(respuesta, "Docente matematica")
        self.assertContains(respuesta, "Rector")
        for secreto in ("director@lsmb.cl", "docente@lsmb.cl", "12345678", "44444444", "FUENTE", "Fuente", "PEDRO", "Pedro"):
            self.assertNotContains(respuesta, secreto)

    def test_un_solo_cuenta_usa_singular(self):
        respuesta = self.revisar("rector")
        self.assertContains(respuesta, "Confirmar y crear 1 cuenta")
        self.assertNotContains(respuesta, "1 cuentas")

    def test_planilla_con_problemas_no_ofrece_confirmar(self):
        malo = list(PERSONAS["rector"])
        malo[1] = 0  # dígito verificador incorrecto
        respuesta = self.revisar(contenido=xlsx([malo, PERSONAS["docente"]]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(respuesta.context["puede_confirmar"])
        self.assertEqual(respuesta.context["resultado"].problemas[0][0], 2)
        self.assertContains(respuesta, "No se guardó nada")
        self.assertContains(respuesta, "dígito verificador")
        self.assertNotContains(respuesta, 'name="datos"')
        self.assertNotContains(respuesta, "Confirmar y crear")

    def test_sin_nada_nuevo_no_ofrece_confirmar(self):
        self.confirmar(token_de(self.revisar("rector", "docente")))
        antes = totales()
        respuesta = self.revisar("rector", "docente")
        self.assertContains(respuesta, "No hay nada nuevo que crear")
        self.assertNotContains(respuesta, 'name="datos"')
        self.assertEqual(respuesta.context["resultado"].ya_existian, 2)
        self.assertEqual(totales(), antes)

    def test_sin_archivo_vuelve_a_la_pestana_con_un_mensaje(self):
        respuesta = self.client.post(reverse("revisar_personal"), {})
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("Elige el archivo", mensajes(respuesta)[0])

    def test_archivo_que_no_es_xlsx(self):
        respuesta = self.revisar(contenido=b"RUN;DV\n", nombre="personal.csv")
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn(".xlsx", mensajes(respuesta)[0])

    def test_archivo_corrupto(self):
        respuesta = self.revisar(contenido=b"esto no es un excel")
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("No se pudo abrir la planilla", mensajes(respuesta)[0])

    def test_faltan_columnas(self):
        respuesta = self.revisar(contenido=xlsx([("a", "b")], encabezado=["Nombre", "Edad"]))
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("Faltan las columnas", mensajes(respuesta)[0])

    def test_planilla_sin_filas(self):
        respuesta = self.revisar(contenido=xlsx([]))
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("no tiene filas", mensajes(respuesta)[0])

    def test_demasiadas_filas(self):
        with patch.object(personal_web, "MAX_FILAS", 2):
            respuesta = self.revisar("rector", "docente", "auxiliar")
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("más de 2 filas", mensajes(respuesta)[0])

    def test_archivo_muy_pesado(self):
        with patch.object(personal_web, "MAX_BYTES", 10):
            respuesta = self.revisar("rector")
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("pesa más de", mensajes(respuesta)[0])

    def test_faltan_migraciones_de_permisos(self):
        from alertas.models import Permiso

        Permiso.objects.filter(codigo="revisar_alertas").delete()
        respuesta = self.revisar("rector")
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("ejecuta primero las migraciones", mensajes(respuesta)[0])

    def test_solo_post(self):
        self.assertEqual(self.client.get(reverse("revisar_personal")).status_code, 405)


class ConfirmarTests(BasePersonal):
    def test_flujo_completo_crea_cargos_funcionarios_y_cuentas(self):
        antes = totales()
        informe = self.revisar("rector", "inspgral", "inspectora", "social", "docente", "auxiliar", "informatico")
        resultado = informe.context["resultado"]
        respuesta = self.confirmar(token_de(informe))
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("Personal cargado", mensajes(respuesta)[0])
        self.assertIn("Cuentas nuevas: 7", mensajes(respuesta)[0])
        despues = totales()
        self.assertEqual(despues[0] - antes[0], resultado.funcionarios_nuevos)
        self.assertEqual(despues[1] - antes[1], resultado.cuentas_nuevas)
        roles = {c.funcionario.email: c.rol.nombre for c in Cuenta.objects.select_related("funcionario", "rol")}
        self.assertEqual(roles["director@lsmb.cl"], "Rector")
        self.assertEqual(roles["inspectora@lsmb.cl"], "Inspector")
        self.assertEqual(roles["docente@lsmb.cl"], "Profesor")
        self.assertEqual(roles["social@lsmb.cl"], "Trabajadora social")
        self.assertEqual(roles["informatico@lsmb.cl"], "Administrador")
        self.assertEqual(roles["auxiliar@lsmb.cl"], "Funcionario")
        self.assertTrue(Cuenta.objects.get(funcionario__email="director@lsmb.cl").activo)

    def test_lo_creado_coincide_con_lo_que_mostro_el_informe(self):
        informe = self.revisar("rector", "docente")
        resultado = informe.context["resultado"]
        self.confirmar(token_de(informe))
        self.assertEqual(Funcionario.objects.filter(email__in=["director@lsmb.cl", "docente@lsmb.cl"]).count(), 2)
        self.assertEqual(sorted(Cargo.objects.filter(nombre__in=resultado.cargos_nuevos).values_list("nombre", flat=True)),
                         sorted(resultado.cargos_nuevos))
        self.assertEqual(set(Rol.objects.filter(nombre__in=resultado.roles_nuevos).values_list("nombre", flat=True)),
                         set(resultado.roles_nuevos))

    def test_confirmar_dos_veces_no_duplica(self):
        token = token_de(self.revisar("rector", "docente"))
        self.confirmar(token)
        antes = totales()
        respuesta = self.confirmar(token)
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("Cuentas nuevas: 0", mensajes(respuesta)[-1])
        self.assertEqual(totales(), antes)

    def test_los_datos_personales_no_quedan_en_la_sesion(self):
        informe = self.revisar("rector")
        self.confirmar(token_de(informe))
        sesion = str(dict(self.client.session))
        self.assertNotIn("director@lsmb.cl", sesion)
        self.assertNotIn("12345678", sesion)

    def test_texto_alterado(self):
        token = token_de(self.revisar("rector"))
        antes = totales()
        respuesta = self.confirmar(token[:-2] + ("aa" if token[-2:] != "aa" else "bb"))
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("no son válidos", mensajes(respuesta)[0])
        self.assertEqual(totales(), antes)

    def test_sin_texto(self):
        antes = totales()
        for envio in ({}, {"datos": ""}):
            with self.subTest(envio=envio):
                respuesta = self.client.post(reverse("confirmar_personal"), envio)
                self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
                self.assertIn("no son válidos", mensajes(respuesta)[0])
        self.assertEqual(totales(), antes)

    def test_texto_vencido(self):
        token = token_de(self.revisar("rector"))
        antes = totales()
        with patch("django.core.signing.time.time", return_value=time.time() + personal_web.VIGENCIA_SEGUNDOS + 60):
            respuesta = self.confirmar(token)
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("venció", mensajes(respuesta)[0])
        self.assertEqual(totales(), antes)

    def test_texto_de_otro_usuario(self):
        filas = leer_planilla(BytesIO(xlsx(personas("rector"))))
        ajeno = personal_web.empaquetar(filas, self.usuario_id + 1000)
        antes = totales()
        respuesta = self.confirmar(ajeno)
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("no son válidos", mensajes(respuesta)[0])
        self.assertEqual(totales(), antes)

    def test_texto_firmado_para_otra_cosa(self):
        from django.core import signing

        antes = totales()
        respuesta = self.confirmar(signing.dumps({"u": self.usuario_id, "filas": []}, salt="otra.cosa"))
        self.assertIn("no son válidos", mensajes(respuesta)[0])
        self.assertEqual(totales(), antes)

    def test_si_el_mundo_cambia_entre_el_informe_y_la_confirmacion_no_guarda_nada(self):
        token = token_de(self.revisar("rector", "docente"))
        cargo = Cargo.objects.get_or_create(nombre="Otro")[0]
        # Alguien creó al director con otro correo después del informe.
        Funcionario.objects.create(cargo=cargo, rut="12345678-5", nombre="Otro", email="otro@lsmb.cl")
        antes = totales()
        respuesta = self.confirmar(token)
        self.assertEqual(respuesta.status_code, 200)
        self.assertTemplateUsed(respuesta, "administracion/personal_informe.html")
        self.assertTrue(respuesta.context["resultado"].problemas)
        self.assertFalse(respuesta.context["puede_confirmar"])
        self.assertContains(respuesta, "No se guardó nada")
        self.assertEqual(totales(), antes, "con un problema no se crea ni siquiera el resto")

    def test_conflicto_de_base_de_datos(self):
        token = token_de(self.revisar("rector"))
        with patch("administracion.views.servicio_accesos.crear_accesos", side_effect=IntegrityError):
            respuesta = self.confirmar(token)
        self.assertRedirects(respuesta, TAB, fetch_redirect_response=False)
        self.assertIn("cambió mientras confirmabas", mensajes(respuesta)[0])

    def test_avisos_viajan_en_el_mensaje(self):
        Estado.objects.all().delete()
        token = token_de(self.revisar("rector"))
        respuesta = self.confirmar(token)
        self.assertIn("No hay estados de alerta no ideales", mensajes(respuesta)[0])

    def test_solo_post(self):
        self.assertEqual(self.client.get(reverse("confirmar_personal")).status_code, 405)


class PermisosTests(TestCase):
    def setUp(self):
        call_command("sembrar_estados", stdout=StringIO())

    def probar(self, permisos):
        crear_funcionario_autenticado(self.client, permisos=permisos)
        filas = leer_planilla(BytesIO(xlsx(personas("rector"))))
        usuario_id = self.client.session["_auth_user_id"]
        token = personal_web.empaquetar(filas, int(usuario_id))
        antes = totales()
        revisar = self.client.post(reverse("revisar_personal"), {"archivo": subida(xlsx(personas("rector")))})
        confirmar = self.client.post(reverse("confirmar_personal"), {"datos": token})
        return antes, revisar, confirmar

    def comprobar_bloqueado(self, permisos):
        antes, revisar, confirmar = self.probar(permisos)
        self.assertEqual(revisar.status_code, 403)
        self.assertEqual(confirmar.status_code, 403)
        self.assertEqual(totales(), antes)

    def test_sin_permisos_no_se_puede_ni_revisar_ni_confirmar(self):
        self.comprobar_bloqueado(())

    def test_con_otros_permisos_pero_sin_cargar_datos_tampoco(self):
        self.comprobar_bloqueado(("configurar_umbrales", "revisar_alertas"))

    def test_con_cargar_datos_se_puede(self):
        antes, revisar, confirmar = self.probar(("cargar_datos",))
        self.assertEqual(revisar.status_code, 200)
        self.assertEqual(confirmar.status_code, 302)
        self.assertEqual(totales()[1] - antes[1], 1)

    def test_sin_sesion_redirige_al_login(self):
        for nombre in ("revisar_personal", "confirmar_personal"):
            with self.subTest(ruta=nombre):
                respuesta = self.client.post(reverse(nombre), {})
                self.assertEqual(respuesta.status_code, 302)
                self.assertEqual(respuesta["Location"].split("?")[0], reverse("login"))


class ServicioPersonalWebTests(SimpleTestCase):
    def fila(self, **cambios):
        datos = dict(numero=2, run=12345678, dv=5, nombre="JUAN", paterno="PÉREZ", materno=None,
                     funcion="Director", correo="juan@lsmb.cl")
        datos.update(cambios)
        return FilaPersonal(**datos)

    def test_ida_y_vuelta_conserva_las_filas(self):
        filas = [self.fila(), self.fila(numero=3, run=12345678.0, dv="K", materno="DÍAZ")]
        self.assertEqual(personal_web.desempaquetar(personal_web.empaquetar(filas, 7), 7), filas)

    def test_valores_raros_se_guardan_como_texto(self):
        import datetime

        fila = self.fila(funcion=datetime.date(2026, 1, 2))
        (vuelta,) = personal_web.desempaquetar(personal_web.empaquetar([fila], 7), 7)
        self.assertEqual(vuelta.funcion, "2026-01-02")

    def test_el_texto_es_de_un_usuario(self):
        token = personal_web.empaquetar([self.fila()], 7)
        with self.assertRaises(AccesosError):
            personal_web.desempaquetar(token, 8)

    def test_filas_mal_formadas_firmadas_por_el_sistema(self):
        from django.core import signing

        for datos in ({"u": 7}, {"u": 7, "filas": [[1, 2]]}, {"filas": []}):
            with self.subTest(datos=datos):
                token = signing.dumps(datos, salt=personal_web.SAL)
                with self.assertRaises(AccesosError):
                    personal_web.desempaquetar(token, 7)

    def test_extension_en_mayusculas(self):
        archivo = subida(xlsx([PERSONAS["rector"]]), nombre="PERSONAL.XLSX")
        self.assertEqual(len(personal_web.leer_subida(archivo)), 1)
