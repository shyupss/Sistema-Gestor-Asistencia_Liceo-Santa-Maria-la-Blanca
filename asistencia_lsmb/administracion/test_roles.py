"""Roles desde Administración → Accesos: servicio, formulario y pantallas, con sus protecciones."""
import itertools

from django.test import TestCase
from django.urls import reverse

from administracion.forms_roles import RolForm
from administracion.services import roles as servicio
from administracion.services.admin_sistema import ROL_ADMIN
from alertas.models import Cargo, Cuenta, Estado, EstadoNotificaRol, Funcionario, Permiso, Rol, RolPermiso
from alertas.queries.destinatario_queries import estados_que_notifica_el_rol, funcionarios_con_permiso
from alertas.services import ver_como
from inicio.test_utils import crear_funcionario_autenticado

GESTIONAR = "gestionar_accesos"
REVISAR = "revisar_alertas"


class Base(TestCase):
    def setUp(self):
        self.cargo = Cargo.objects.create(nombre="Cargo de prueba")
        self.leve = Estado.objects.create(nombre="Leve", umbral_minimo=70, es_no_ideal=True)
        self.grave = Estado.objects.create(nombre="Grave", umbral_minimo=0, es_no_ideal=True)
        self.bien = Estado.objects.create(nombre="Bien", umbral_minimo=90, es_no_ideal=False)
        self.p = {codigo: Permiso.objects.get(codigo=codigo) for codigo in (GESTIONAR, REVISAR, "cargar_datos")}
        self._n = itertools.count(1)

    def _rol(self, nombre, *codigos, alcance=Rol.ALCANCE_SELECCIONADOS, niveles=(), recibe_todos=False):
        rol = Rol.objects.create(nombre=nombre, alcance=alcance, recibe_todos_los_cursos_marcados=recibe_todos)
        for codigo in codigos:
            RolPermiso.objects.create(rol=rol, permiso=Permiso.objects.get(codigo=codigo))
        for nivel in niveles:
            EstadoNotificaRol.objects.create(rol=rol, estado=nivel)
        return rol

    def _cuenta(self, rol, activa=True, funcionario_activo=True):
        n = next(self._n)
        funcionario = Funcionario.objects.create(
            cargo=self.cargo, rut=f"{n}0000000-{n}", nombre=f"Funcionario {n}", email=f"f{n}@liceo.cl",
            activo=funcionario_activo,
        )
        return Cuenta.objects.create(funcionario=funcionario, rol=rol, activo=activa)

    def _datos(self, **cambios):
        datos = {
            "nombre": "Orientadora", "descripcion": "", "alcance": Rol.ALCANCE_SELECCIONADOS,
            "recibe_todos": False, "permisos": [], "niveles_correo": [],
        }
        datos.update(cambios)
        return datos


class ServicioTests(Base):
    def test_el_rol_del_sistema_se_reconoce_sin_importar_mayusculas_ni_espacios(self):
        self.assertTrue(servicio.es_rol_del_sistema(Rol(nombre=ROL_ADMIN)))
        self.assertTrue(servicio.es_rol_del_sistema(Rol(nombre=f"  {ROL_ADMIN.upper()} ")))
        self.assertFalse(servicio.es_rol_del_sistema(Rol(nombre="Administrador")))

    def test_crear_guarda_campos_permisos_y_niveles(self):
        rol = servicio.guardar_rol(
            None, nombre="Orientadora", descripcion="Apoya a los cursos", alcance=Rol.ALCANCE_TODOS, recibe_todos=False,
            permisos=[self.p[REVISAR]], niveles_correo=[self.grave],
        )
        rol.refresh_from_db()
        self.assertEqual((rol.nombre, rol.descripcion, rol.alcance), ("Orientadora", "Apoya a los cursos", Rol.ALCANCE_TODOS))
        self.assertFalse(rol.recibe_todos_los_cursos_marcados)
        self.assertEqual(set(rol.permisos_asignados.values_list("permiso__codigo", flat=True)), {REVISAR})
        self.assertEqual(set(rol.estados_notificados.values_list("estado_id", flat=True)), {self.grave.pk})

    def test_crear_con_recibe_todos(self):
        rol = servicio.guardar_rol(
            None, nombre="Social", descripcion="", alcance=Rol.ALCANCE_TODOS, recibe_todos=True,
            permisos=[self.p[REVISAR]], niveles_correo=[],
        )
        self.assertTrue(Rol.objects.get(pk=rol.pk).recibe_todos_los_cursos_marcados)

    def test_editar_reemplaza_permisos_y_niveles_sin_duplicar(self):
        rol = self._rol("Orientadora", REVISAR, "cargar_datos", niveles=[self.leve])
        servicio.guardar_rol(
            rol, nombre="Orientación", descripcion="x", alcance=Rol.ALCANCE_TODOS, recibe_todos=False,
            permisos=[self.p[REVISAR], self.p[GESTIONAR]], niveles_correo=[self.leve, self.grave],
        )
        rol.refresh_from_db()
        self.assertEqual(rol.nombre, "Orientación")
        self.assertEqual(
            sorted(rol.permisos_asignados.values_list("permiso__codigo", flat=True)), sorted([REVISAR, GESTIONAR]),
        )
        self.assertEqual(rol.estados_notificados.count(), 2)
        servicio.guardar_rol(
            rol, nombre="Orientación", descripcion="x", alcance=Rol.ALCANCE_TODOS, recibe_todos=False,
            permisos=[], niveles_correo=[],
        )
        self.assertEqual(rol.permisos_asignados.count(), 0)
        self.assertEqual(rol.estados_notificados.count(), 0)

    def test_editar_no_toca_los_avisos_de_niveles_ideales(self):
        rol = self._rol("Orientadora", REVISAR, niveles=[self.leve])
        EstadoNotificaRol.objects.create(rol=rol, estado=self.bien)
        servicio.guardar_rol(
            rol, nombre="Orientadora", descripcion="", alcance=Rol.ALCANCE_SELECCIONADOS, recibe_todos=False,
            permisos=[self.p[REVISAR]], niveles_correo=[],
        )
        self.assertEqual(set(rol.estados_notificados.values_list("estado_id", flat=True)), {self.bien.pk})

    def test_no_modifica_el_rol_del_sistema(self):
        rol = self._rol(ROL_ADMIN, GESTIONAR, alcance=Rol.ALCANCE_TODOS)
        with self.assertRaises(servicio.RolError):
            servicio.guardar_rol(
                rol, nombre="Otro", descripcion="", alcance=Rol.ALCANCE_SELECCIONADOS, recibe_todos=False,
                permisos=[], niveles_correo=[],
            )
        rol.refresh_from_db()
        self.assertEqual(rol.nombre, ROL_ADMIN)
        self.assertEqual(rol.permisos_asignados.count(), 1)

    def test_dos_roles_con_el_mismo_nombre_no_se_pueden_guardar_por_el_servicio(self):
        self._rol("Orientadora")
        with self.assertRaises(Exception):
            servicio.guardar_rol(
                None, nombre="Orientadora", descripcion="", alcance=Rol.ALCANCE_TODOS, recibe_todos=False,
                permisos=[], niveles_correo=[],
            )

    def test_no_se_puede_quitar_gestionar_accesos_al_ultimo_rol_que_lo_da(self):
        rol = self._rol("Gestores", GESTIONAR)
        self._cuenta(rol)
        for permisos in ([], [self.p[REVISAR]]):
            with self.subTest(permisos=permisos), self.assertRaises(servicio.RolError):
                servicio.guardar_rol(
                    rol, nombre="Gestores", descripcion="", alcance=Rol.ALCANCE_TODOS, recibe_todos=False,
                    permisos=permisos, niveles_correo=[],
                )
        self.assertTrue(rol.permisos_asignados.filter(permiso__codigo=GESTIONAR).exists())

    def test_si_otro_rol_da_el_permiso_a_una_cuenta_activa_si_se_puede_quitar(self):
        rol = self._rol("Gestores", GESTIONAR)
        self._cuenta(rol)
        otro = self._rol("Otros gestores", GESTIONAR)
        self._cuenta(otro)
        servicio.guardar_rol(
            rol, nombre="Gestores", descripcion="", alcance=Rol.ALCANCE_TODOS, recibe_todos=False,
            permisos=[], niveles_correo=[],
        )
        self.assertFalse(rol.permisos_asignados.exists())

    def test_las_cuentas_o_funcionarios_inactivos_no_cuentan_como_gestores(self):
        rol = self._rol("Gestores", GESTIONAR)
        self._cuenta(rol)
        otro = self._rol("Otros gestores", GESTIONAR)
        self._cuenta(otro, activa=False)
        self._cuenta(otro, funcionario_activo=False)
        with self.assertRaises(servicio.RolError):
            servicio.guardar_rol(
                rol, nombre="Gestores", descripcion="", alcance=Rol.ALCANCE_TODOS, recibe_todos=False,
                permisos=[], niveles_correo=[],
            )

    def test_un_rol_que_nadie_activo_usa_puede_perder_el_permiso(self):
        rol = self._rol("Gestores sin uso", GESTIONAR)
        self._cuenta(rol, activa=False)
        servicio.guardar_rol(
            rol, nombre="Gestores sin uso", descripcion="", alcance=Rol.ALCANCE_TODOS, recibe_todos=False,
            permisos=[], niveles_correo=[],
        )
        self.assertFalse(rol.permisos_asignados.exists())

    def test_quitar_otros_permisos_al_ultimo_rol_gestor_si_se_puede(self):
        rol = self._rol("Gestores", GESTIONAR, REVISAR)
        self._cuenta(rol)
        servicio.guardar_rol(
            rol, nombre="Gestores", descripcion="", alcance=Rol.ALCANCE_TODOS, recibe_todos=False,
            permisos=[self.p[GESTIONAR]], niveles_correo=[],
        )
        self.assertEqual(rol.permisos_asignados.count(), 1)

    def test_eliminar_un_rol_sin_cuentas_deja_sus_cargos_sin_rol_por_defecto(self):
        rol = self._rol("Orientadora", REVISAR, niveles=[self.leve])
        Cargo.objects.filter(pk=self.cargo.pk).update(rol_por_defecto=rol)
        self.assertEqual(servicio.eliminar_rol(rol), 1)
        self.assertFalse(Rol.objects.filter(pk=rol.pk).exists())
        self.assertFalse(RolPermiso.objects.filter(rol_id=rol.pk).exists())
        self.assertFalse(EstadoNotificaRol.objects.filter(rol_id=rol.pk).exists())
        self.assertIsNone(Cargo.objects.get(pk=self.cargo.pk).rol_por_defecto)

    def test_no_se_elimina_un_rol_con_cuentas(self):
        rol = self._rol("Orientadora")
        self._cuenta(rol)
        with self.assertRaisesMessage(servicio.RolError, "1 cuenta lo usa"):
            servicio.eliminar_rol(rol)
        self._cuenta(rol)
        with self.assertRaisesMessage(servicio.RolError, "2 cuentas lo usan"):
            servicio.eliminar_rol(rol)
        self.assertTrue(Rol.objects.filter(pk=rol.pk).exists())

    def test_no_se_elimina_el_rol_del_sistema(self):
        rol = self._rol(ROL_ADMIN)
        with self.assertRaises(servicio.RolError):
            servicio.eliminar_rol(rol)
        self.assertTrue(Rol.objects.filter(pk=rol.pk).exists())

    def test_datos_iniciales_del_formulario(self):
        rol = self._rol("Orientadora", REVISAR, alcance=Rol.ALCANCE_TODOS, niveles=[self.leve], recibe_todos=True)
        EstadoNotificaRol.objects.create(rol=rol, estado=self.bien)
        datos = servicio.datos_iniciales(rol)
        self.assertEqual(datos["nombre"], "Orientadora")
        self.assertEqual(datos["alcance"], Rol.ALCANCE_TODOS)
        self.assertTrue(datos["recibe_todos"])
        self.assertEqual(datos["permisos"], [self.p[REVISAR].pk])
        self.assertEqual(datos["niveles_correo"], [self.leve.pk])

    def test_los_niveles_de_correo_son_los_no_ideales_del_mas_bajo_al_mas_alto(self):
        self.assertEqual(list(servicio.niveles_de_correo()), [self.grave, self.leve])

    def test_la_lista_trae_los_totales(self):
        rol = self._rol("Orientadora", REVISAR)
        self._cuenta(rol)
        self._cuenta(rol)
        Cargo.objects.filter(pk=self.cargo.pk).update(rol_por_defecto=rol)
        fila = servicio.roles_para_listar().get(pk=rol.pk)
        self.assertEqual((fila.total_cuentas, fila.total_cargos), (2, 1))

    def test_un_rol_creado_aqui_entra_al_envio_de_correos(self):
        rol = servicio.guardar_rol(
            None, nombre="Orientadora", descripcion="", alcance=Rol.ALCANCE_TODOS, recibe_todos=False,
            permisos=[self.p[REVISAR]], niveles_correo=[self.leve],
        )
        cuenta = self._cuenta(rol)
        self.assertIn(cuenta.funcionario, list(funcionarios_con_permiso(REVISAR)))
        self.assertEqual(estados_que_notifica_el_rol(rol), [self.leve.pk])


class FormularioTests(Base):
    def _form(self, rol=None, **cambios):
        datos = self._datos(**cambios)
        datos = {
            "nombre": datos["nombre"], "descripcion": datos["descripcion"], "alcance": datos["alcance"],
            "permisos": [p.pk for p in datos["permisos"]], "niveles_correo": [n.pk for n in datos["niveles_correo"]],
            **({"recibe_todos": "on"} if datos["recibe_todos"] else {}),
        }
        return RolForm(datos, rol=rol)

    def test_un_formulario_completo_es_valido(self):
        form = self._form(permisos=[self.p[REVISAR]], niveles_correo=[self.leve])
        self.assertTrue(form.is_valid(), form.errors)
        guardado = form.datos_para_guardar()
        self.assertEqual(guardado["nombre"], "Orientadora")
        self.assertEqual(guardado["permisos"], [self.p[REVISAR]])
        self.assertEqual(guardado["niveles_correo"], [self.leve])

    def test_el_nombre_se_limpia_y_no_puede_ser_vacio(self):
        form = self._form(nombre="  Orientadora   de  apoyo ")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["nombre"], "Orientadora de apoyo")
        for nombre in ("", "   "):
            with self.subTest(nombre=nombre):
                self.assertIn("nombre", self._form(nombre=nombre).errors)

    def test_el_nombre_no_puede_pasar_de_50_letras(self):
        self.assertIn("nombre", self._form(nombre="x" * 51).errors)
        self.assertNotIn("nombre", self._form(nombre="x" * 50).errors)

    def test_nombre_repetido_sin_importar_mayusculas(self):
        self._rol("Orientadora")
        form = self._form(nombre="ORIENTADORA")
        self.assertIn("Ya existe un rol con ese nombre.", form.errors["nombre"])

    def test_al_editar_se_puede_guardar_con_el_mismo_nombre(self):
        rol = self._rol("Orientadora")
        self.assertTrue(self._form(rol=rol, nombre="Orientadora").is_valid())

    def test_el_nombre_del_rol_del_sistema_esta_reservado(self):
        for nombre in (ROL_ADMIN, ROL_ADMIN.lower(), f" {ROL_ADMIN} "):
            with self.subTest(nombre=nombre):
                self.assertIn("nombre", self._form(nombre=nombre).errors)

    def test_el_alcance_debe_ser_uno_de_los_dos(self):
        self.assertIn("alcance", self._form(alcance="otro").errors)
        self.assertIn("alcance", self._form(alcance="").errors)

    def test_pedir_correo_exige_revisar_alertas(self):
        for cambios in ({"niveles_correo": [self.leve]}, {"recibe_todos": True}):
            with self.subTest(cambios=list(cambios)):
                form = self._form(**cambios)
                self.assertIn("Revisar alertas", " ".join(form.errors["permisos"]))
        self.assertTrue(self._form(recibe_todos=True, permisos=[self.p[REVISAR]]).is_valid())

    def test_sin_correo_no_hace_falta_revisar_alertas(self):
        self.assertTrue(self._form(permisos=[self.p["cargar_datos"]]).is_valid())

    def test_ids_que_no_existen_se_rechazan(self):
        form = RolForm({"nombre": "X", "alcance": Rol.ALCANCE_TODOS, "permisos": [999999], "niveles_correo": [999999]})
        self.assertIn("permisos", form.errors)
        self.assertIn("niveles_correo", form.errors)

    def test_un_nivel_ideal_no_se_acepta_como_aviso(self):
        form = RolForm({"nombre": "X", "alcance": Rol.ALCANCE_TODOS, "niveles_correo": [self.bien.pk]})
        self.assertIn("niveles_correo", form.errors)

    def test_el_formulario_avisa_que_no_se_puede_quitar_el_ultimo_gestor(self):
        rol = self._rol("Gestores", GESTIONAR)
        self._cuenta(rol)
        form = self._form(rol=rol, nombre="Gestores", permisos=[])
        self.assertIn("Gestionar accesos", " ".join(form.errors["permisos"]))


class VistasBase(Base):
    def setUp(self):
        super().setUp()
        self.admin = crear_funcionario_autenticado(self.client, permisos=(GESTIONAR,))
        self.rol_sesion = Rol.objects.get(nombre="Rol de sesión de prueba")

    def _post_crear(self, **cambios):
        datos = self._datos(**cambios)
        envio = {
            "nombre": datos["nombre"], "descripcion": datos["descripcion"], "alcance": datos["alcance"],
            "permisos": [p.pk for p in datos["permisos"]], "niveles_correo": [n.pk for n in datos["niveles_correo"]],
        }
        if datos["recibe_todos"]:
            envio["recibe_todos"] = "on"
        return self.client.post(reverse("crear_rol"), envio, follow=True)

    def _envio_editar(self, rol, **cambios):
        datos = servicio.datos_iniciales(rol)
        datos.update(cambios)
        envio = {
            "nombre": datos["nombre"], "descripcion": datos["descripcion"], "alcance": datos["alcance"],
            "permisos": [getattr(p, "pk", p) for p in datos["permisos"]],
            "niveles_correo": [getattr(n, "pk", n) for n in datos["niveles_correo"]],
        }
        if datos["recibe_todos"]:
            envio["recibe_todos"] = "on"
        return envio


class ListaTests(VistasBase):
    def test_la_pagina_lista_los_roles_con_lo_que_dan(self):
        rol = self._rol("Orientadora", REVISAR, alcance=Rol.ALCANCE_TODOS, niveles=[self.leve])
        self._cuenta(rol)
        respuesta = self.client.get(reverse("accesos"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Orientadora")
        self.assertContains(respuesta, "Todos los cursos")
        self.assertContains(respuesta, "Revisar alertas")
        self.assertContains(respuesta, "Leve")
        self.assertContains(respuesta, reverse("editar_rol", args=[rol.pk]))

    def test_el_rol_del_sistema_no_ofrece_editar_ni_eliminar(self):
        rol = self._rol(ROL_ADMIN, GESTIONAR, alcance=Rol.ALCANCE_TODOS)
        respuesta = self.client.get(reverse("accesos"))
        self.assertContains(respuesta, "Del sistema")
        self.assertContains(respuesta, "Lo mantiene el sistema")
        self.assertNotContains(respuesta, reverse("editar_rol", args=[rol.pk]))
        self.assertNotContains(respuesta, reverse("eliminar_rol", args=[rol.pk]))

    def test_un_rol_en_uso_no_ofrece_eliminar_y_uno_sin_uso_si(self):
        en_uso = self._rol("En uso")
        self._cuenta(en_uso)
        libre = self._rol("Libre")
        respuesta = self.client.get(reverse("accesos"))
        self.assertNotContains(respuesta, reverse("eliminar_rol", args=[en_uso.pk]))
        self.assertContains(respuesta, reverse("eliminar_rol", args=[libre.pk]))
        self.assertContains(respuesta, "En uso")

    def test_la_lista_muestra_si_recibe_todo_o_nada(self):
        self._rol("Social", REVISAR, recibe_todos=True, alcance=Rol.ALCANCE_TODOS)
        self._rol("Sin correo", REVISAR)
        respuesta = self.client.get(reverse("accesos"))
        self.assertContains(respuesta, "Todos los cursos con alertas")
        self.assertContains(respuesta, "No recibe")

    def test_un_nombre_con_etiquetas_se_escapa(self):
        self._rol("<script>alert(1)</script>")
        respuesta = self.client.get(reverse("accesos"))
        self.assertNotContains(respuesta, "<script>alert(1)</script>")
        self.assertContains(respuesta, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_hay_un_acceso_para_crear_roles(self):
        self.assertContains(self.client.get(reverse("accesos")), reverse("crear_rol"))


class CrearTests(VistasBase):
    def test_el_formulario_ofrece_permisos_y_niveles(self):
        respuesta = self.client.get(reverse("crear_rol"))
        self.assertEqual(respuesta.status_code, 200)
        for permiso in Permiso.objects.all():
            self.assertContains(respuesta, permiso.nombre)
            self.assertContains(respuesta, f'name="permisos" value="{permiso.pk}"')
        self.assertContains(respuesta, f'name="niveles_correo" value="{self.leve.pk}"')
        self.assertContains(respuesta, f'name="niveles_correo" value="{self.grave.pk}"')
        self.assertNotContains(respuesta, f'name="niveles_correo" value="{self.bien.pk}"')
        self.assertContains(respuesta, 'name="recibe_todos"')

    def test_crear_un_rol_completo(self):
        respuesta = self._post_crear(
            nombre="Orientadora", descripcion="Apoya", alcance=Rol.ALCANCE_TODOS,
            permisos=[self.p[REVISAR], self.p["cargar_datos"]], niveles_correo=[self.grave],
        )
        self.assertContains(respuesta, "Rol «Orientadora» creado.")
        rol = Rol.objects.get(nombre="Orientadora")
        self.assertEqual(rol.alcance, Rol.ALCANCE_TODOS)
        self.assertEqual(
            set(rol.permisos_asignados.values_list("permiso__codigo", flat=True)), {REVISAR, "cargar_datos"},
        )
        self.assertEqual(set(rol.estados_notificados.values_list("estado_id", flat=True)), {self.grave.pk})
        self.assertRedirects(
            self.client.post(reverse("crear_rol"), {"nombre": "Otra", "alcance": Rol.ALCANCE_TODOS}), reverse("accesos"),
        )

    def test_un_formulario_invalido_no_crea_nada_y_conserva_lo_marcado(self):
        self._rol("Orientadora")
        respuesta = self._post_crear(
            nombre="orientadora", permisos=[self.p[REVISAR]], niveles_correo=[self.leve], alcance=Rol.ALCANCE_TODOS,
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Ya existe un rol con ese nombre.")
        self.assertEqual(Rol.objects.filter(nombre__iexact="orientadora").count(), 1)
        html = respuesta.content.decode()
        self.assertRegex(html, rf'name="permisos" value="{self.p[REVISAR].pk}"\s*checked')
        self.assertRegex(html, rf'name="niveles_correo" value="{self.leve.pk}"\s*checked')
        self.assertRegex(html, rf'name="alcance" value="{Rol.ALCANCE_TODOS}" checked')

    def test_correo_sin_revisar_alertas_se_rechaza_con_el_motivo(self):
        respuesta = self._post_crear(nombre="Sin permiso", niveles_correo=[self.leve])
        self.assertContains(respuesta, "necesita el permiso «Revisar alertas»")
        self.assertFalse(Rol.objects.filter(nombre="Sin permiso").exists())

    def test_el_nombre_del_rol_del_sistema_no_se_puede_crear(self):
        respuesta = self._post_crear(nombre=ROL_ADMIN)
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(Rol.objects.filter(nombre=ROL_ADMIN).exists())

    def test_un_rol_nuevo_aparece_para_asignarlo_en_la_configuracion_de_alertas(self):
        self._post_crear(nombre="Orientadora", permisos=[self.p[REVISAR]], niveles_correo=[self.leve])
        from alertas.services.configuracion_service import catalogo

        self.assertIn("Orientadora", {fila["nombre"] for fila in catalogo()["roles"]})


class EditarTests(VistasBase):
    def test_el_formulario_viene_con_lo_que_tiene_el_rol(self):
        rol = self._rol("Orientadora", REVISAR, alcance=Rol.ALCANCE_TODOS, niveles=[self.leve], recibe_todos=True)
        html = self.client.get(reverse("editar_rol", args=[rol.pk])).content.decode()
        self.assertIn('value="Orientadora"', html)
        self.assertRegex(html, rf'name="permisos" value="{self.p[REVISAR].pk}"\s*checked')
        self.assertNotRegex(html, rf'name="permisos" value="{self.p["cargar_datos"].pk}"\s*checked')
        self.assertRegex(html, rf'name="niveles_correo" value="{self.leve.pk}"\s*checked')
        self.assertNotRegex(html, rf'name="niveles_correo" value="{self.grave.pk}"\s*checked')
        self.assertRegex(html, rf'name="alcance" value="{Rol.ALCANCE_TODOS}" checked')
        self.assertRegex(html, r'name="recibe_todos"\s*checked')

    def test_avisa_a_cuantas_cuentas_afecta(self):
        rol = self._rol("Orientadora", REVISAR)
        self._cuenta(rol)
        self._cuenta(rol)
        self.assertContains(self.client.get(reverse("editar_rol", args=[rol.pk])), "<b>2</b> cuentas")
        sola = self._rol("Sola", REVISAR)
        self._cuenta(sola)
        self.assertContains(self.client.get(reverse("editar_rol", args=[sola.pk])), "<b>1</b> cuenta:")
        sin = self._rol("Sin cuentas", REVISAR)
        self.assertNotContains(self.client.get(reverse("editar_rol", args=[sin.pk])), "cuentas:")

    def test_guardar_cambios(self):
        rol = self._rol("Orientadora", REVISAR, niveles=[self.leve])
        self._cuenta(rol)
        envio = self._envio_editar(
            rol, nombre="Orientación", permisos=[self.p[REVISAR], self.p["cargar_datos"]],
            niveles_correo=[self.leve, self.grave], alcance=Rol.ALCANCE_TODOS,
        )
        respuesta = self.client.post(reverse("editar_rol", args=[rol.pk]), envio, follow=True)
        self.assertContains(respuesta, "Rol «Orientación» actualizado. Los cambios ya aplican a 1 cuenta.")
        rol.refresh_from_db()
        self.assertEqual((rol.nombre, rol.alcance), ("Orientación", Rol.ALCANCE_TODOS))
        self.assertEqual(rol.permisos_asignados.count(), 2)
        self.assertEqual(rol.estados_notificados.count(), 2)

    def test_guardar_un_rol_sin_cuentas_no_menciona_cuentas(self):
        rol = self._rol("Orientadora", REVISAR)
        respuesta = self.client.post(reverse("editar_rol", args=[rol.pk]), self._envio_editar(rol), follow=True)
        self.assertContains(respuesta, "Rol «Orientadora» actualizado.")
        self.assertNotContains(respuesta, "ya aplican")

    def test_el_rol_del_sistema_no_se_edita(self):
        rol = self._rol(ROL_ADMIN, GESTIONAR, alcance=Rol.ALCANCE_TODOS)
        url = reverse("editar_rol", args=[rol.pk])
        self.assertContains(self.client.get(url, follow=True), "lo mantiene el sistema")
        envio = self._envio_editar(rol, nombre="Otro nombre", permisos=[])
        self.client.post(url, envio)
        rol.refresh_from_db()
        self.assertEqual(rol.nombre, ROL_ADMIN)
        self.assertEqual(rol.permisos_asignados.count(), 1)

    def test_nadie_se_quita_el_acceso_a_si_mismo(self):
        """El rol de la sesión es el único con `gestionar_accesos`: no se le puede quitar."""
        envio = self._envio_editar(self.rol_sesion, permisos=[])
        respuesta = self.client.post(reverse("editar_rol", args=[self.rol_sesion.pk]), envio)
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "nadie podría volver a administrar los accesos")
        self.assertTrue(self.rol_sesion.permisos_asignados.filter(permiso__codigo=GESTIONAR).exists())
        self.assertEqual(self.client.get(reverse("accesos")).status_code, 200)

    def test_con_otro_gestor_si_se_puede_quitar_el_propio(self):
        otro = self._rol("Otros gestores", GESTIONAR)
        self._cuenta(otro)
        envio = self._envio_editar(self.rol_sesion, permisos=[self.p["cargar_datos"]])
        respuesta = self.client.post(reverse("editar_rol", args=[self.rol_sesion.pk]), envio)
        self.assertEqual(respuesta.status_code, 302)

    def test_rol_inexistente_da_404(self):
        self.assertEqual(self.client.get(reverse("editar_rol", args=[999999])).status_code, 404)


class EliminarTests(VistasBase):
    def test_eliminar_un_rol_libre(self):
        rol = self._rol("Libre", REVISAR)
        Cargo.objects.filter(pk=self.cargo.pk).update(rol_por_defecto=rol)
        respuesta = self.client.post(reverse("eliminar_rol", args=[rol.pk]), follow=True)
        self.assertContains(respuesta, "Rol «Libre» eliminado. 1 cargo quedó sin rol por defecto.")
        self.assertFalse(Rol.objects.filter(pk=rol.pk).exists())

    def test_eliminar_sin_cargos_no_los_menciona(self):
        rol = self._rol("Libre")
        respuesta = self.client.post(reverse("eliminar_rol", args=[rol.pk]), follow=True)
        self.assertContains(respuesta, "Rol «Libre» eliminado.")
        self.assertNotContains(respuesta, "sin rol por defecto")

    def test_un_rol_con_cuentas_no_se_elimina(self):
        rol = self._rol("En uso")
        self._cuenta(rol)
        respuesta = self.client.post(reverse("eliminar_rol", args=[rol.pk]), follow=True)
        self.assertContains(respuesta, "No se puede eliminar «En uso»")
        self.assertTrue(Rol.objects.filter(pk=rol.pk).exists())

    def test_el_rol_de_la_propia_sesion_no_se_elimina(self):
        respuesta = self.client.post(reverse("eliminar_rol", args=[self.rol_sesion.pk]), follow=True)
        self.assertContains(respuesta, "No se puede eliminar")
        self.assertTrue(Rol.objects.filter(pk=self.rol_sesion.pk).exists())

    def test_el_rol_del_sistema_no_se_elimina(self):
        rol = self._rol(ROL_ADMIN)
        respuesta = self.client.post(reverse("eliminar_rol", args=[rol.pk]), follow=True)
        self.assertContains(respuesta, "lo mantiene el sistema")
        self.assertTrue(Rol.objects.filter(pk=rol.pk).exists())

    def test_solo_acepta_post(self):
        rol = self._rol("Libre")
        self.assertEqual(self.client.get(reverse("eliminar_rol", args=[rol.pk])).status_code, 405)
        self.assertTrue(Rol.objects.filter(pk=rol.pk).exists())

    def test_rol_inexistente_da_404(self):
        self.assertEqual(self.client.post(reverse("eliminar_rol", args=[999999])).status_code, 404)


class SoloLecturaTests(VistasBase):
    def test_en_ver_como_se_puede_mirar_pero_no_cambiar(self):
        RolPermiso.objects.create(rol=self.rol_sesion, permiso=Permiso.objects.get(codigo=ver_como.PERMISO_VER_COMO))
        simulado = self._rol("Rol simulado", GESTIONAR, alcance=Rol.ALCANCE_TODOS)
        libre = self._rol("Libre")
        sesion = self.client.session
        sesion[ver_como.CLAVE_SESION] = {"rol_id": simulado.pk, "cursos": []}
        sesion.save()
        self.assertEqual(self.client.get(reverse("accesos")).status_code, 200)
        self.assertEqual(self.client.get(reverse("editar_rol", args=[libre.pk])).status_code, 200)
        casos = (
            (reverse("crear_rol"), {"nombre": "Nuevo", "alcance": Rol.ALCANCE_TODOS}),
            (reverse("editar_rol", args=[libre.pk]), {"nombre": "Cambiado", "alcance": Rol.ALCANCE_TODOS}),
            (reverse("eliminar_rol", args=[libre.pk]), {}),
        )
        for url, datos in casos:
            with self.subTest(url=url):
                respuesta = self.client.post(url, datos)
                self.assertEqual(respuesta.status_code, 403)
                self.assertIn("solo lectura", respuesta.content.decode())
        self.assertFalse(Rol.objects.filter(nombre__in=("Nuevo", "Cambiado")).exists())
        self.assertTrue(Rol.objects.filter(pk=libre.pk).exists())
