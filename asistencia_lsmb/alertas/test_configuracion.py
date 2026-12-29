"""Configuración de alertas (H15): serializar, validar y guardar el `config`, reclasificación y endpoints.

Las fechas son relativas a hoy: los períodos abarcan hoy, así que los tests no dependen del día en que se corren.
Los nombres de los niveles y de los roles no importan: la lógica solo mira umbrales y `emite_alerta`.
"""
import copy
import datetime
import json
import re
from pathlib import Path
from unittest import mock

from django.db import transaction
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from academico.models import Alumno, Curso, EstadoMatricula, Matricula, PeriodoAcademico
from alertas.models import (
    Alerta, Cargo, ConfigGeneral, Cuenta, Estado, EstadoAlumno, EstadoNotificaRol, Funcionario,
    HistorialEstadoAlumno, Permiso, Rol, RolPermiso,
)
from alertas.services import configuracion_service as servicio
from alertas.services import niveles as servicio_niveles
from alertas.services import reclasificacion
from alertas.services.alertas_service import MOTIVO_CAMBIO_ESTADO, MOTIVO_RECUPERADO, reconciliar_alertas
from alertas.services.configuracion_service import (
    ConfigInvalida, NivelEnUso, catalogo, datos_config, guardar_config, puede_configurar, serializar_config,
    validar_forma,
)
from alertas.services.reclasificacion import reclasificar_alumnos
from alertas.views import configuracion as vistas
from asistencia.services import asistencia_service
from inicio.test_utils import autenticar_funcionario

UN_DIA = datetime.timedelta(days=1)
CORREO = "configura@liceo.cl"


# ---------------------------------------------------------------------
# Datos y utilidades
# ---------------------------------------------------------------------

def _nivel(id_, nombre, desde, color="rojo", emite=True, roles=()):
    return {
        "id": id_, "nombre": nombre, "desde": desde, "color": color, "emite_alerta": emite,
        "notificar": {"roles": list(roles), "funcionarios": []},
    }


def _payload():
    """Un `config` válido que no depende de la base de datos (los ids de niveles y de roles son inventados)."""
    return {
        "periodo": {"desde": "2026-03-01", "hasta": "2026-12-01"},
        "destinatarios": {"roles": [], "funcionarios": [], "correos": []},
        "frecuencia": {"modo": "semanal", "dia_semana": 1, "mensual_tipo": "dia_mes", "dia_mes": 1},
        "meta": 85,
        "niveles": [
            _nivel(1, "Nivel 1", 0, "rojo", True, [1]),
            _nivel(2, "Nivel 2", 75, "amarillo", True, [2]),
            _nivel(3, "Nivel 3", 85, "azul", False),
            _nivel(4, "Nivel 4", 95, "verde", False),
        ],
    }


def _poner(config, *ruta, valor):
    destino = config
    for clave in ruta[:-1]:
        destino = destino[clave]
    destino[ruta[-1]] = valor
    return config


def _quitar(config, *ruta):
    destino = config
    for clave in ruta[:-1]:
        destino = destino[clave]
    del destino[ruta[-1]]
    return config


# ---------------------------------------------------------------------
# Validación (sin base de datos)
# ---------------------------------------------------------------------

class ValidarFormaTests(SimpleTestCase):
    def test_un_config_valido_se_acepta(self):
        config = validar_forma(_payload())
        self.assertEqual(config["meta"], 85)
        self.assertEqual([n["id"] for n in config["niveles"]], [1, 2, 3, 4])
        self.assertEqual(config["niveles"][0]["roles"], [1])
        self.assertEqual(config["frecuencia"]["modo"], "semanal")
        self.assertEqual(config["periodo"], {"desde": datetime.date(2026, 3, 1), "hasta": datetime.date(2026, 12, 1)})

    def test_el_nombre_se_recorta(self):
        config = validar_forma(_poner(_payload(), "niveles", 0, "nombre", valor="  Nivel 1  "))
        self.assertEqual(config["niveles"][0]["nombre"], "Nivel 1")

    def test_las_fechas_vacias_o_ausentes_son_sin_limite(self):
        for periodo in ({"desde": "", "hasta": ""}, {"desde": None, "hasta": None}, {}, None):
            with self.subTest(periodo=periodo):
                config = validar_forma(_poner(_payload(), "periodo", valor=periodo))
                self.assertEqual(config["periodo"], {"desde": None, "hasta": None})
        self.assertEqual(validar_forma(_quitar(_payload(), "periodo"))["periodo"], {"desde": None, "hasta": None})

    def test_se_puede_dejar_una_sola_fecha(self):
        config = validar_forma(_poner(_payload(), "periodo", valor={"desde": "2026-03-01", "hasta": ""}))
        self.assertEqual(config["periodo"], {"desde": datetime.date(2026, 3, 1), "hasta": None})

    def test_destinatarios_ausentes_o_vacios_se_aceptan(self):
        validar_forma(_quitar(_payload(), "destinatarios"))
        validar_forma(_poner(_payload(), "destinatarios", valor=None))
        validar_forma(_poner(_payload(), "destinatarios", valor={}))

    def test_limites_validos(self):
        validar_forma(_poner(_poner(_payload(), "meta", valor=0), "frecuencia", "dia_mes", valor=31))
        validar_forma(_poner(_payload(), "meta", valor=100))
        validar_forma(_poner(_payload(), "frecuencia", "dia_semana", valor=7))
        # Nombre de exactamente 20 caracteres, el color por defecto del modelo y el último "desde" en 99.
        validar_forma(_poner(_payload(), "niveles", 0, "nombre", valor="x" * 20))
        validar_forma(_poner(_payload(), "niveles", 0, "color", valor="gris"))
        validar_forma(_poner(_payload(), "niveles", 3, "desde", valor=99))

    def test_dos_y_ocho_niveles_se_aceptan(self):
        dos = _payload()
        dos["niveles"] = [_nivel(1, "A", 0), _nivel(2, "B", 50)]
        validar_forma(dos)
        ocho = _payload()
        ocho["niveles"] = [_nivel(i, f"N{i}", (i - 1) * 10) for i in range(1, 9)]
        validar_forma(ocho)

    def test_los_niveles_nuevos_llevan_id_negativo(self):
        config = _payload()
        config["niveles"][1]["id"] = -1
        config["niveles"][2]["id"] = -2
        validar_forma(config)

    def _casos_invalidos(self):
        """(descripción, campo esperado, función que rompe un config válido)."""
        def con(*ruta, valor):
            return lambda c: _poner(c, *ruta, valor=valor)

        def sin(*ruta):
            return lambda c: _quitar(c, *ruta)

        return [
            # general
            ("meta negativa", "meta", con("meta", valor=-1)),
            ("meta mayor a 100", "meta", con("meta", valor=101)),
            ("meta en texto", "meta", con("meta", valor="85")),
            ("meta decimal", "meta", con("meta", valor=85.5)),
            ("meta booleana", "meta", con("meta", valor=True)),
            ("meta nula", "meta", con("meta", valor=None)),
            ("sin meta", "meta", sin("meta")),
            ("sin frecuencia", "frecuencia", sin("frecuencia")),
            ("modo desconocido", "frecuencia.modo", con("frecuencia", "modo", valor="anual")),
            ("día de la semana 0", "frecuencia.dia_semana", con("frecuencia", "dia_semana", valor=0)),
            ("día de la semana 8", "frecuencia.dia_semana", con("frecuencia", "dia_semana", valor=8)),
            ("día de la semana en texto", "frecuencia.dia_semana", con("frecuencia", "dia_semana", valor="1")),
            ("tipo mensual desconocido", "frecuencia.mensual_tipo", con("frecuencia", "mensual_tipo", valor="x")),
            ("sin tipo mensual", "frecuencia.mensual_tipo", sin("frecuencia", "mensual_tipo")),
            ("día del mes 0", "frecuencia.dia_mes", con("frecuencia", "dia_mes", valor=0)),
            ("día del mes 32", "frecuencia.dia_mes", con("frecuencia", "dia_mes", valor=32)),
            # período
            ("fecha que no existe", "periodo.desde", con("periodo", "desde", valor="2026-13-01")),
            ("fecha con otro formato", "periodo.desde", con("periodo", "desde", valor="01/03/2026")),
            ("fecha que no es texto", "periodo.hasta", con("periodo", "hasta", valor=5)),
            ("hasta anterior a desde", "periodo.hasta", con("periodo", "hasta", valor="2026-02-28")),
            ("período que no es objeto", "periodo", con("periodo", valor="2026")),
            # destinatarios todavía no soportados
            ("roles destinatarios", "destinatarios.roles", con("destinatarios", "roles", valor=[1])),
            ("funcionarios destinatarios", "destinatarios.funcionarios", con("destinatarios", "funcionarios", valor=[1])),
            ("correos destinatarios", "destinatarios.correos", con("destinatarios", "correos", valor=["a@b.cl"])),
            ("destinatarios que no es objeto", "destinatarios", con("destinatarios", valor="x")),
            ("funcionarios por nivel", "niveles[2].notificar.funcionarios",
             con("niveles", 2, "notificar", "funcionarios", valor=[1])),
            # cantidad de niveles
            ("sin niveles", "niveles", sin("niveles")),
            ("niveles que no es lista", "niveles", con("niveles", valor={})),
            ("un solo nivel", "niveles", lambda c: c.__setitem__("niveles", c["niveles"][:1])),
            ("nueve niveles", "niveles",
             lambda c: c.__setitem__("niveles", [_nivel(i, f"N{i}", (i - 1) * 5) for i in range(1, 10)])),
            ("nivel que no es objeto", "niveles[1]", con("niveles", 1, valor=3)),
            # umbrales
            ("el primero no empieza en 0", "niveles[0].desde", con("niveles", 0, "desde", valor=5)),
            ("umbral repetido", "niveles[1].desde", con("niveles", 1, "desde", valor=0)),
            ("umbral decreciente", "niveles[2].desde", con("niveles", 2, "desde", valor=70)),
            ("umbral igual al anterior", "niveles[2].desde", con("niveles", 2, "desde", valor=75)),
            ("umbral 100", "niveles[3].desde", con("niveles", 3, "desde", valor=100)),
            ("umbral negativo", "niveles[1].desde", con("niveles", 1, "desde", valor=-1)),
            ("umbral decimal", "niveles[1].desde", con("niveles", 1, "desde", valor=75.5)),
            ("umbral booleano", "niveles[1].desde", con("niveles", 1, "desde", valor=True)),
            ("umbral en texto", "niveles[1].desde", con("niveles", 1, "desde", valor="75")),
            ("nivel sin umbral", "niveles[1].desde", sin("niveles", 1, "desde")),
            # nombre
            ("nombre vacío", "niveles[1].nombre", con("niveles", 1, "nombre", valor="")),
            ("nombre de solo espacios", "niveles[1].nombre", con("niveles", 1, "nombre", valor="   ")),
            ("nombre de 21 caracteres", "niveles[1].nombre", con("niveles", 1, "nombre", valor="x" * 21)),
            ("nombre repetido", "niveles[1].nombre", con("niveles", 1, "nombre", valor="Nivel 1")),
            ("nombre repetido sin distinguir mayúsculas", "niveles[2].nombre", con("niveles", 2, "nombre", valor="NIVEL 2")),
            ("nombre repetido tras recortar", "niveles[1].nombre", con("niveles", 1, "nombre", valor=" Nivel 1 ")),
            ("nombre que no es texto", "niveles[1].nombre", con("niveles", 1, "nombre", valor=5)),
            # color y emite_alerta
            ("color desconocido", "niveles[1].color", con("niveles", 1, "color", valor="magenta")),
            ("emite_alerta en texto", "niveles[1].emite_alerta", con("niveles", 1, "emite_alerta", valor="si")),
            ("emite_alerta numérico", "niveles[1].emite_alerta", con("niveles", 1, "emite_alerta", valor=1)),
            # ids
            ("id 0", "niveles[1].id", con("niveles", 1, "id", valor=0)),
            ("id en texto", "niveles[1].id", con("niveles", 1, "id", valor="2")),
            ("id repetido", "niveles[1].id", con("niveles", 1, "id", valor=1)),
            ("id nuevo repetido", "niveles[3].id",
             lambda c: (_poner(c, "niveles", 2, "id", valor=-1), _poner(c, "niveles", 3, "id", valor=-1))),
            # notificar
            ("sin notificar", "niveles[1].notificar", sin("niveles", 1, "notificar")),
            ("roles repetidos", "niveles[0].notificar.roles", con("niveles", 0, "notificar", "roles", valor=[1, 1])),
            ("roles que no son ids", "niveles[0].notificar.roles", con("niveles", 0, "notificar", "roles", valor=["a"])),
            ("rol con id 0", "niveles[0].notificar.roles", con("niveles", 0, "notificar", "roles", valor=[0])),
            ("roles que no es lista", "niveles[0].notificar.roles", con("niveles", 0, "notificar", "roles", valor="1")),
        ]

    def test_cada_regla_del_contrato_se_rechaza_con_su_campo(self):
        for descripcion, campo, romper in self._casos_invalidos():
            with self.subTest(descripcion):
                config = _payload()
                romper(config)
                with self.assertRaises(ConfigInvalida) as contexto:
                    validar_forma(config)
                self.assertEqual(contexto.exception.campo, campo)
                self.assertTrue(contexto.exception.mensaje)

    def test_lo_que_no_es_un_objeto_se_rechaza(self):
        for datos in (None, [], "x", 3):
            with self.subTest(datos=datos):
                with self.assertRaises(ConfigInvalida) as contexto:
                    validar_forma(datos)
                self.assertEqual(contexto.exception.campo, "config")


# ---------------------------------------------------------------------
# Base con niveles, roles y funcionarios
# ---------------------------------------------------------------------

class ConfigBase(TestCase):
    def setUp(self):
        self.ahora = timezone.now()
        self.hoy = timezone.localdate(self.ahora)
        self.n1 = Estado.objects.create(nombre="Nivel 1", umbral_minimo=0, es_no_ideal=True, color="rojo")
        self.n2 = Estado.objects.create(nombre="Nivel 2", umbral_minimo=75, es_no_ideal=True, color="amarillo")
        self.n3 = Estado.objects.create(nombre="Nivel 3", umbral_minimo=85, es_no_ideal=False, color="azul")
        self.n4 = Estado.objects.create(nombre="Nivel 4", umbral_minimo=95, es_no_ideal=False, color="verde")
        self.rol_a = Rol.objects.create(nombre="Rol A")
        self.rol_b = Rol.objects.create(nombre="Rol B")
        self.rol_c = Rol.objects.create(nombre="Rol C")
        EstadoNotificaRol.objects.create(estado=self.n1, rol=self.rol_a)
        EstadoNotificaRol.objects.create(estado=self.n1, rol=self.rol_b)
        EstadoNotificaRol.objects.create(estado=self.n2, rol=self.rol_c)

    def _config(self):
        """El `config` guardado, listo para modificarlo y volver a enviarlo."""
        return copy.deepcopy(serializar_config())

    def _nivel_de(self, config, estado):
        return next(n for n in config["niveles"] if n["id"] == estado.pk)

    def _roles_de(self, estado):
        return set(EstadoNotificaRol.objects.filter(estado=estado).values_list("rol_id", flat=True))

    def _recargar(self, estado):
        return Estado.objects.get(pk=estado.pk)


# ---------------------------------------------------------------------
# Lo que recibe la página
# ---------------------------------------------------------------------

class SerializarTests(ConfigBase):
    def test_entrega_los_niveles_ordenados_por_umbral(self):
        config = serializar_config()
        self.assertEqual(config["niveles"], [
            {"id": self.n1.pk, "nombre": "Nivel 1", "desde": 0, "color": "rojo", "emite_alerta": True,
             "notificar": {"roles": sorted([self.rol_a.pk, self.rol_b.pk]), "funcionarios": []}},
            {"id": self.n2.pk, "nombre": "Nivel 2", "desde": 75, "color": "amarillo", "emite_alerta": True,
             "notificar": {"roles": [self.rol_c.pk], "funcionarios": []}},
            {"id": self.n3.pk, "nombre": "Nivel 3", "desde": 85, "color": "azul", "emite_alerta": False,
             "notificar": {"roles": [], "funcionarios": []}},
            {"id": self.n4.pk, "nombre": "Nivel 4", "desde": 95, "color": "verde", "emite_alerta": False,
             "notificar": {"roles": [], "funcionarios": []}},
        ])

    def test_el_orden_lo_da_el_umbral_y_no_el_id(self):
        Estado.objects.filter(pk=self.n1.pk).update(umbral_minimo=50)
        Estado.objects.filter(pk=self.n4.pk).update(umbral_minimo=0)
        self.assertEqual(
            [n["id"] for n in serializar_config()["niveles"]],
            [self.n4.pk, self.n1.pk, self.n2.pk, self.n3.pk],
        )

    def test_la_configuracion_general_sale_de_config_general(self):
        ConfigGeneral.objects.filter(pk=1).update(modo="mensual", dia_semana_envio=3, dia_mes_envio=15, meta_asistencia=88)
        config = serializar_config()
        self.assertEqual(config["frecuencia"], {"modo": "mensual", "dia_semana": 3, "mensual_tipo": "dia_mes", "dia_mes": 15})
        self.assertEqual(config["meta"], 88)

    def test_el_tipo_mensual_y_la_ventana_salen_de_config_general(self):
        ConfigGeneral.objects.filter(pk=1).update(
            mensual_tipo="ultimo_habil",
            periodo_envio_desde=datetime.date(2026, 3, 2), periodo_envio_hasta=datetime.date(2026, 12, 18),
        )
        config = serializar_config()
        self.assertEqual(config["frecuencia"]["mensual_tipo"], "ultimo_habil")
        self.assertEqual(config["periodo"], {"desde": "2026-03-02", "hasta": "2026-12-18"})

    def test_la_ventana_puede_salir_con_un_solo_lado(self):
        ConfigGeneral.objects.filter(pk=1).update(periodo_envio_desde=datetime.date(2026, 3, 2))
        self.assertEqual(serializar_config()["periodo"], {"desde": "2026-03-02", "hasta": None})
        ConfigGeneral.objects.filter(pk=1).update(periodo_envio_desde=None, periodo_envio_hasta=datetime.date(2026, 12, 18))
        self.assertEqual(serializar_config()["periodo"], {"desde": None, "hasta": "2026-12-18"})

    def test_lo_que_todavia_no_se_guarda_sale_vacio(self):
        config = serializar_config()
        self.assertEqual(config["periodo"], {"desde": None, "hasta": None})
        self.assertEqual(config["destinatarios"], {"roles": [], "funcionarios": [], "correos": []})
        for nivel in config["niveles"]:
            self.assertEqual(nivel["notificar"]["funcionarios"], [])

    def test_un_nivel_que_no_emite_no_notifica_aunque_queden_filas(self):
        EstadoNotificaRol.objects.create(estado=self.n3, rol=self.rol_a)
        self.assertEqual(self._nivel_de(serializar_config(), self.n3)["notificar"]["roles"], [])

    def test_un_umbral_con_decimales_sale_como_decimal(self):
        Estado.objects.filter(pk=self.n2.pk).update(umbral_minimo="87.50")
        Estado.objects.filter(pk=self.n3.pk).update(umbral_minimo="90")
        self.assertEqual(self._nivel_de(serializar_config(), self.n2)["desde"], 87.5)
        self.assertIsInstance(self._nivel_de(serializar_config(), self.n3)["desde"], int)

    def test_lo_que_entrega_es_json(self):
        json.dumps(datos_config())

    def test_el_catalogo_trae_roles_y_funcionarios_activos(self):
        cargo = Cargo.objects.create(nombre="Cargo de prueba")
        Funcionario.objects.create(cargo=cargo, rut="1-9", nombre="Zeta", email="z@liceo.cl")
        activo = Funcionario.objects.create(cargo=cargo, rut="2-7", nombre="Alfa", email="a@liceo.cl")
        Funcionario.objects.create(cargo=cargo, rut="3-5", nombre="Inactivo", email="i@liceo.cl", activo=False)
        datos = catalogo()
        self.assertEqual([r["nombre"] for r in datos["roles"]], ["Rol A", "Rol B", "Rol C"])
        self.assertEqual(datos["roles"][0], {"id": self.rol_a.pk, "nombre": "Rol A"})
        self.assertEqual([f["nombre"] for f in datos["funcionarios"]], ["Alfa", "Zeta"])
        self.assertEqual(datos["funcionarios"][0], {"id": activo.pk, "nombre": "Alfa", "cargo": "Cargo de prueba"})

    def test_datos_config_junta_config_y_catalogo(self):
        datos = datos_config()
        self.assertEqual(set(datos), {"config", "catalogo"})
        self.assertEqual(datos["config"], serializar_config())


# ---------------------------------------------------------------------
# Guardado
# ---------------------------------------------------------------------

class GuardarTests(ConfigBase):
    def test_guarda_los_niveles_y_la_configuracion_general(self):
        config = self._config()
        n2 = self._nivel_de(config, self.n2)
        n2.update(nombre="Vigilancia", desde=80, color="naranja")
        n3 = self._nivel_de(config, self.n3)
        n3.update(emite_alerta=True, notificar={"roles": [self.rol_a.pk], "funcionarios": []})
        config["meta"] = 90
        config["frecuencia"] = {"modo": "mensual", "dia_semana": 3, "mensual_tipo": "dia_mes", "dia_mes": 15}

        guardar_config(config, ahora=self.ahora)

        n2_bd = self._recargar(self.n2)
        self.assertEqual((n2_bd.nombre, n2_bd.umbral_minimo, n2_bd.color), ("Vigilancia", 80, "naranja"))
        self.assertTrue(self._recargar(self.n3).es_no_ideal)
        self.assertEqual(self._roles_de(self.n3), {self.rol_a.pk})
        general = ConfigGeneral.obtener()
        self.assertEqual(
            (general.modo, general.dia_semana_envio, general.dia_mes_envio, general.meta_asistencia),
            ("mensual", 3, 15, 90),
        )

    def test_guarda_el_tipo_mensual(self):
        for tipo in ("primer_habil", "ultimo_habil", "dia_mes"):
            with self.subTest(tipo=tipo):
                config = self._config()
                config["frecuencia"] = {"modo": "mensual", "dia_semana": 3, "mensual_tipo": tipo, "dia_mes": 15}
                respuesta = guardar_config(config, ahora=self.ahora)
                self.assertEqual(ConfigGeneral.obtener().mensual_tipo, tipo)
                self.assertEqual(respuesta["frecuencia"]["mensual_tipo"], tipo)

    def test_guarda_la_ventana_de_envio(self):
        config = self._config()
        config["periodo"] = {"desde": "2026-03-02", "hasta": "2026-12-18"}
        respuesta = guardar_config(config, ahora=self.ahora)
        general = ConfigGeneral.obtener()
        self.assertEqual((general.periodo_envio_desde, general.periodo_envio_hasta),
                         (datetime.date(2026, 3, 2), datetime.date(2026, 12, 18)))
        self.assertEqual(respuesta["periodo"], {"desde": "2026-03-02", "hasta": "2026-12-18"})

    def test_la_ventana_se_guarda_con_un_solo_lado(self):
        config = self._config()
        config["periodo"] = {"desde": "2026-03-02", "hasta": ""}
        guardar_config(config, ahora=self.ahora)
        general = ConfigGeneral.obtener()
        self.assertEqual((general.periodo_envio_desde, general.periodo_envio_hasta), (datetime.date(2026, 3, 2), None))

    def test_una_ventana_vacia_o_ausente_quita_la_que_hubiera(self):
        for vacia in ({"desde": "", "hasta": ""}, {"desde": None, "hasta": None}, {}, None, "ausente"):
            with self.subTest(vacia=vacia):
                ConfigGeneral.objects.filter(pk=1).update(
                    periodo_envio_desde=datetime.date(2026, 3, 2), periodo_envio_hasta=datetime.date(2026, 12, 18),
                )
                config = self._config()
                if vacia == "ausente":
                    del config["periodo"]
                else:
                    config["periodo"] = vacia
                guardar_config(config, ahora=self.ahora)
                general = ConfigGeneral.obtener()
                self.assertEqual((general.periodo_envio_desde, general.periodo_envio_hasta), (None, None))

    def test_guardar_lo_mismo_que_se_leyo_no_cambia_la_ventana_ni_el_tipo(self):
        ConfigGeneral.objects.filter(pk=1).update(
            mensual_tipo="primer_habil",
            periodo_envio_desde=datetime.date(2026, 3, 2), periodo_envio_hasta=datetime.date(2026, 12, 18),
        )
        antes = serializar_config()
        guardar_config(self._config(), ahora=self.ahora)
        self.assertEqual(serializar_config(), antes)

    def test_la_ventana_y_el_tipo_no_tocan_la_hora_ni_si_esta_activo(self):
        hora = datetime.time(9, 30)
        ConfigGeneral.objects.filter(pk=1).update(activa=False, hora_envio=hora)
        config = self._config()
        config["frecuencia"]["mensual_tipo"] = "ultimo_habil"
        config["periodo"] = {"desde": "2026-03-02", "hasta": "2026-12-18"}
        guardar_config(config, ahora=self.ahora)
        general = ConfigGeneral.obtener()
        self.assertEqual((general.activa, general.hora_envio), (False, hora))

    def test_devuelve_lo_que_quedo_guardado(self):
        config = self._config()
        self._nivel_de(config, self.n2).update(desde=70)
        config["meta"] = 80
        respuesta = guardar_config(config, ahora=self.ahora)
        self.assertEqual(respuesta, serializar_config())
        self.assertEqual(respuesta["meta"], 80)
        self.assertEqual(self._nivel_de(respuesta, self.n2)["desde"], 70)

    def test_guardar_lo_mismo_no_cambia_nada(self):
        antes = serializar_config()
        with mock.patch.object(servicio, "reclasificar_alumnos") as reclasificar, \
                mock.patch.object(servicio, "reconciliar_alertas") as reconciliar:
            despues = guardar_config(copy.deepcopy(antes), ahora=self.ahora)
        self.assertEqual(despues, antes)
        reclasificar.assert_not_called()
        reconciliar.assert_not_called()

    def test_un_nivel_con_id_negativo_se_crea_y_se_devuelve_con_su_id_real(self):
        config = self._config()
        nuevo = _nivel(-1, "Vigilancia", 90, "violeta", True, [self.rol_b.pk])
        config["niveles"].insert(3, nuevo)  # entre el de 85 y el de 95
        respuesta = guardar_config(config, ahora=self.ahora)

        self.assertEqual(Estado.objects.count(), 5)
        creado = Estado.objects.get(nombre="Vigilancia")
        self.assertGreater(creado.pk, 0)
        self.assertEqual((creado.umbral_minimo, creado.color, creado.es_no_ideal), (90, "violeta", True))
        self.assertEqual(self._roles_de(creado), {self.rol_b.pk})
        self.assertEqual([n["id"] for n in respuesta["niveles"]], [self.n1.pk, self.n2.pk, self.n3.pk, creado.pk, self.n4.pk])
        self.assertNotIn(-1, [n["id"] for n in respuesta["niveles"]])

    def test_un_nivel_que_no_viene_se_elimina(self):
        config = self._config()
        config["niveles"] = [n for n in config["niveles"] if n["id"] != self.n4.pk]
        guardar_config(config, ahora=self.ahora)
        self.assertFalse(Estado.objects.filter(pk=self.n4.pk).exists())
        self.assertEqual(Estado.objects.count(), 3)

    def test_eliminar_un_nivel_se_lleva_sus_roles(self):
        config = self._config()
        config["niveles"] = [n for n in config["niveles"] if n["id"] != self.n2.pk]
        guardar_config(config, ahora=self.ahora)
        self.assertFalse(EstadoNotificaRol.objects.filter(rol=self.rol_c).exists())

    def test_los_roles_de_un_nivel_se_reemplazan_por_el_conjunto_enviado(self):
        config = self._config()
        self._nivel_de(config, self.n1)["notificar"]["roles"] = [self.rol_b.pk, self.rol_c.pk]
        guardar_config(config, ahora=self.ahora)
        self.assertEqual(self._roles_de(self.n1), {self.rol_b.pk, self.rol_c.pk})
        self.assertEqual(EstadoNotificaRol.objects.filter(estado=self.n1).count(), 2)
        self.assertEqual(self._roles_de(self.n2), {self.rol_c.pk})

    def test_un_nivel_que_no_emite_no_guarda_roles(self):
        config = self._config()
        n1 = self._nivel_de(config, self.n1)
        n1["emite_alerta"] = False
        n1["notificar"]["roles"] = [self.rol_a.pk]  # el front conserva la selección y la envía
        n3 = self._nivel_de(config, self.n3)
        n3["notificar"]["roles"] = [self.rol_b.pk]
        guardar_config(config, ahora=self.ahora)
        self.assertFalse(self._recargar(self.n1).es_no_ideal)
        self.assertEqual(self._roles_de(self.n1), set())
        self.assertEqual(self._roles_de(self.n3), set())

    def test_dos_niveles_pueden_intercambiar_el_nombre(self):
        config = self._config()
        self._nivel_de(config, self.n1)["nombre"] = "Nivel 2"
        self._nivel_de(config, self.n2)["nombre"] = "Nivel 1"
        guardar_config(config, ahora=self.ahora)
        self.assertEqual(self._recargar(self.n1).nombre, "Nivel 2")
        self.assertEqual(self._recargar(self.n2).nombre, "Nivel 1")

    def test_un_nombre_liberado_por_un_nivel_eliminado_se_puede_reutilizar(self):
        config = self._config()
        config["niveles"] = [n for n in config["niveles"] if n["id"] != self.n4.pk]
        self._nivel_de(config, self.n3)["nombre"] = "Nivel 4"
        guardar_config(config, ahora=self.ahora)
        self.assertEqual(self._recargar(self.n3).nombre, "Nivel 4")

    def test_el_reordenamiento_por_umbral_cambia_cual_es_el_mas_grave(self):
        config = self._config()
        # El nivel 2 pasa a ser el de menor umbral: la lista debe ir ordenada por "desde".
        n1, n2, n3, n4 = config["niveles"]
        n2["desde"], n1["desde"] = 0, 60
        config["niveles"] = [n2, n1, n3, n4]
        guardar_config(config, ahora=self.ahora)
        self.assertEqual(servicio_niveles.umbral_critico(), 0)
        self.assertEqual(
            [n["id"] for n in serializar_config()["niveles"]],
            [self.n2.pk, self.n1.pk, self.n3.pk, self.n4.pk],
        )

    def test_conserva_activa_y_hora_envio(self):
        ConfigGeneral.objects.filter(pk=1).update(activa=False, hora_envio=datetime.time(10, 30))
        config = self._config()
        config["meta"] = 60
        guardar_config(config, ahora=self.ahora)
        general = ConfigGeneral.obtener()
        self.assertFalse(general.activa)
        self.assertEqual(general.hora_envio, datetime.time(10, 30))
        self.assertEqual(general.meta_asistencia, 60)

    def test_un_id_que_no_existe_se_rechaza_sin_guardar_nada(self):
        config = self._config()
        config["niveles"][1]["id"] = 99999
        config["meta"] = 50
        with self.assertRaises(ConfigInvalida) as contexto:
            guardar_config(config, ahora=self.ahora)
        self.assertEqual(contexto.exception.campo, "niveles[1].id")
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)
        self.assertEqual(Estado.objects.count(), 4)

    def test_un_rol_que_no_existe_se_rechaza_sin_guardar_nada(self):
        config = self._config()
        config["niveles"][1]["notificar"]["roles"] = [99999]
        config["meta"] = 50
        with self.assertRaises(ConfigInvalida) as contexto:
            guardar_config(config, ahora=self.ahora)
        self.assertEqual(contexto.exception.campo, "niveles[1].notificar.roles")
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)
        self.assertEqual(self._roles_de(self.n2), {self.rol_c.pk})

    def test_un_rol_que_no_existe_se_rechaza_aunque_el_nivel_no_emita(self):
        config = self._config()
        self._nivel_de(config, self.n3)["notificar"]["roles"] = [99999]
        with self.assertRaises(ConfigInvalida):
            guardar_config(config, ahora=self.ahora)

    def test_un_error_de_validacion_no_toca_la_base(self):
        config = self._config()
        config["meta"] = 50
        config["niveles"][1]["desde"] = 0  # no es mayor que el anterior
        with self.assertRaises(ConfigInvalida):
            guardar_config(config, ahora=self.ahora)
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)

    def test_si_falla_la_reclasificacion_no_se_guarda_nada(self):
        config = self._config()
        config["meta"] = 50
        self._nivel_de(config, self.n2).update(nombre="Otro nombre", desde=70)
        with mock.patch.object(servicio, "reclasificar_alumnos", side_effect=RuntimeError("falla")):
            with self.assertRaises(RuntimeError):
                guardar_config(config, ahora=self.ahora)
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)
        n2 = self._recargar(self.n2)
        self.assertEqual((n2.nombre, n2.umbral_minimo), ("Nivel 2", 75))

    def test_si_falla_la_reconciliacion_no_se_guarda_nada(self):
        config = self._config()
        self._nivel_de(config, self.n3).update(emite_alerta=True)
        with mock.patch.object(servicio, "reconciliar_alertas", side_effect=RuntimeError("falla")):
            with self.assertRaises(RuntimeError):
                guardar_config(config, ahora=self.ahora)
        self.assertFalse(self._recargar(self.n3).es_no_ideal)

    def test_solo_se_reclasifica_si_cambian_los_niveles(self):
        sin_efecto = [
            ("meta", lambda c: c.__setitem__("meta", 60)),
            ("frecuencia", lambda c: _poner(c, "frecuencia", "modo", valor="diario")),
            ("nombre", lambda c: self._nivel_de(c, self.n2).update(nombre="Otro")),
            ("color", lambda c: self._nivel_de(c, self.n2).update(color="rosa")),
            ("roles", lambda c: self._nivel_de(c, self.n1).update(
                notificar={"roles": [self.rol_c.pk], "funcionarios": []})),
        ]
        con_efecto = [
            ("umbral", lambda c: self._nivel_de(c, self.n2).update(desde=70)),
            ("emite alerta", lambda c: self._nivel_de(c, self.n3).update(emite_alerta=True)),
            ("nivel nuevo", lambda c: c["niveles"].append(_nivel(-1, "Nuevo", 99, "rosa", False))),
            ("nivel eliminado", lambda c: c.__setitem__("niveles", c["niveles"][:3])),
        ]
        for esperado, casos in ((False, sin_efecto), (True, con_efecto)):
            for descripcion, cambiar in casos:
                with self.subTest(descripcion), transaction.atomic():
                    with mock.patch.object(servicio, "reclasificar_alumnos") as reclasificar, \
                            mock.patch.object(servicio, "reconciliar_alertas") as reconciliar:
                        config = self._config()
                        cambiar(config)
                        guardar_config(config, ahora=self.ahora)
                    self.assertEqual(reclasificar.called, esperado)
                    self.assertEqual(reconciliar.called, esperado)
                    transaction.set_rollback(True)  # cada caso parte del estado inicial


# ---------------------------------------------------------------------
# Niveles que no se pueden quitar
# ---------------------------------------------------------------------

class NivelEnUsoTests(ConfigBase):
    def setUp(self):
        super().setUp()
        self.periodo = PeriodoAcademico.objects.create(
            anio=self.hoy.year, fecha_inicio=self.hoy - 60 * UN_DIA, fecha_fin=self.hoy + 60 * UN_DIA,
        )
        self.alumno = Alumno.objects.create(nombre="Alumno Uno", rut="11111111-1")

    def _sin_n4(self):
        config = self._config()
        config["niveles"] = [n for n in config["niveles"] if n["id"] != self.n4.pk]
        config["meta"] = 50  # otro cambio en el mismo envío: no debe guardarse
        return config

    def _assert_bloqueado(self):
        with self.assertRaises(NivelEnUso) as contexto:
            guardar_config(self._sin_n4(), ahora=self.ahora)
        self.assertEqual(contexto.exception.niveles, [{"id": self.n4.pk, "nombre": "Nivel 4"}])
        self.assertTrue(Estado.objects.filter(pk=self.n4.pk).exists())
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)

    def test_un_nivel_sin_uso_se_puede_quitar(self):
        guardar_config(self._sin_n4(), ahora=self.ahora)
        self.assertFalse(Estado.objects.filter(pk=self.n4.pk).exists())
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 50)

    def test_bloquea_si_un_alumno_esta_en_el_nivel(self):
        EstadoAlumno.objects.create(alumno=self.alumno, periodo=self.periodo, estado=self.n4, porcentaje_asistencia=97)
        self._assert_bloqueado()

    def test_bloquea_si_el_nivel_esta_en_el_historial_como_nuevo(self):
        HistorialEstadoAlumno.objects.create(alumno=self.alumno, periodo=self.periodo, estado_nuevo=self.n4)
        self._assert_bloqueado()

    def test_bloquea_si_el_nivel_esta_en_el_historial_como_anterior(self):
        HistorialEstadoAlumno.objects.create(
            alumno=self.alumno, periodo=self.periodo, estado_nuevo=self.n3, estado_anterior=self.n4,
        )
        self._assert_bloqueado()

    def test_bloquea_si_el_nivel_tiene_alertas_aunque_esten_cerradas(self):
        Alerta.objects.create(
            alumno=self.alumno, periodo=self.periodo, estado=self.n4, fecha_cierre=self.ahora, motivo_cierre="recuperado",
        )
        self._assert_bloqueado()

    def test_avisa_de_todos_los_niveles_bloqueados(self):
        EstadoAlumno.objects.create(alumno=self.alumno, periodo=self.periodo, estado=self.n4, porcentaje_asistencia=97)
        HistorialEstadoAlumno.objects.create(alumno=self.alumno, periodo=self.periodo, estado_nuevo=self.n3)
        config = self._config()
        config["niveles"] = [n for n in config["niveles"] if n["id"] in (self.n1.pk, self.n2.pk)]
        with self.assertRaises(NivelEnUso) as contexto:
            guardar_config(config, ahora=self.ahora)
        self.assertEqual({n["id"] for n in contexto.exception.niveles}, {self.n3.pk, self.n4.pk})

    def _referenciar(self, tipo, nivel, numero):
        """Deja `nivel` referenciado de la forma `tipo`, con un alumno propio para no chocar con las restricciones únicas."""
        alumno = Alumno.objects.create(nombre=f"Alumno {numero}", rut=f"{numero}2222222-{numero}")
        if tipo == "alumno":
            EstadoAlumno.objects.create(alumno=alumno, periodo=self.periodo, estado=nivel, porcentaje_asistencia=50)
        elif tipo == "historial_nuevo":
            HistorialEstadoAlumno.objects.create(alumno=alumno, periodo=self.periodo, estado_nuevo=nivel)
        elif tipo == "historial_anterior":
            HistorialEstadoAlumno.objects.create(
                alumno=alumno, periodo=self.periodo, estado_nuevo=self.n1, estado_anterior=nivel,
            )
        else:
            Alerta.objects.create(
                alumno=alumno, periodo=self.periodo, estado=nivel, fecha_cierre=self.ahora, motivo_cierre="recuperado",
            )

    def test_cada_tipo_de_referencia_se_avisa_aunque_haya_otro_nivel_bloqueado(self):
        # Si el chequeo dejara pasar un tipo de referencia, el borrado fallaría recién con el primer nivel que
        # encuentre y el aviso traería un solo nivel en vez de todos.
        tipos = ("alumno", "historial_nuevo", "historial_anterior", "alerta")
        numero = 10
        for en_n3 in tipos:
            for en_n4 in tipos:
                if en_n3 == en_n4:
                    continue
                numero += 2
                with self.subTest(n3=en_n3, n4=en_n4), transaction.atomic():
                    self._referenciar(en_n3, self.n3, numero)
                    self._referenciar(en_n4, self.n4, numero + 1)
                    config = self._config()
                    config["niveles"] = [n for n in config["niveles"] if n["id"] in (self.n1.pk, self.n2.pk)]
                    with self.assertRaises(NivelEnUso) as contexto:
                        guardar_config(config, ahora=self.ahora)
                    self.assertEqual({n["id"] for n in contexto.exception.niveles}, {self.n3.pk, self.n4.pk})
                    transaction.set_rollback(True)


# ---------------------------------------------------------------------
# Efecto en los alumnos y en las alertas
# ---------------------------------------------------------------------

class ReclasificacionBase(ConfigBase):
    def setUp(self):
        super().setUp()
        self.periodo = self._periodo(self.hoy.year, termina=self.hoy + 60 * UN_DIA)
        self.curso = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="A")
        # Cada alumno en el nivel que le toca con los umbrales de partida: 70 -> n1, 80 -> n2, 90 -> n3, 97 -> n4.
        self.a = self._alumno(1, 70)
        self.b = self._alumno(2, 80)
        self.c = self._alumno(3, 90)
        self.d = self._alumno(4, 97)
        # Crea las alertas de los alumnos que están en niveles que emiten.
        reconciliar_alertas(ahora=self.ahora)

    def _periodo(self, anio, termina):
        return PeriodoAcademico.objects.create(
            anio=anio, fecha_inicio=self.hoy - 120 * UN_DIA, fecha_fin=termina,
        )

    def _alumno(self, numero, porcentaje, periodo=None, curso=None):
        periodo = periodo or self.periodo
        alumno = Alumno.objects.create(nombre=f"Alumno {numero}", rut=f"{numero}1111111-{numero}")
        Matricula.objects.create(
            alumno=alumno, curso=curso or self.curso, periodo=periodo,
            estado_matricula=EstadoMatricula.objects.get_or_create(nombre="vigente")[0],
            fecha_matricula=self.hoy - 30 * UN_DIA,
        )
        estado = Estado.objects.filter(umbral_minimo__lte=porcentaje).order_by("-umbral_minimo").first()
        EstadoAlumno.objects.create(alumno=alumno, periodo=periodo, estado=estado, porcentaje_asistencia=porcentaje)
        return alumno

    def _nivel_del(self, alumno, periodo=None):
        return EstadoAlumno.objects.get(alumno=alumno, periodo=periodo or self.periodo).estado

    def _vigente(self, alumno):
        return Alerta.objects.filter(alumno=alumno, periodo=self.periodo, fecha_cierre__isnull=True).first()

    def _guardar(self, cambiar):
        config = self._config()
        cambiar(config)
        return guardar_config(config, ahora=self.ahora)


class ReclasificarAlumnosTests(ReclasificacionBase):
    def test_sin_cambios_en_los_niveles_no_mueve_a_nadie(self):
        self.assertEqual(reclasificar_alumnos(ahora=self.ahora), 0)
        self.assertFalse(HistorialEstadoAlumno.objects.exists())

    def test_mueve_a_quien_ya_no_corresponde_y_deja_historial(self):
        Estado.objects.filter(pk=self.n3.pk).update(umbral_minimo=92)
        self.assertEqual(reclasificar_alumnos(ahora=self.ahora), 1)
        self.assertEqual(self._nivel_del(self.c), self.n2)
        cambio = HistorialEstadoAlumno.objects.get()
        self.assertEqual((cambio.alumno, cambio.periodo), (self.c, self.periodo))
        self.assertEqual((cambio.estado_anterior, cambio.estado_nuevo), (self.n3, self.n2))

    def test_es_idempotente(self):
        Estado.objects.filter(pk=self.n3.pk).update(umbral_minimo=92)
        reclasificar_alumnos(ahora=self.ahora)
        self.assertEqual(reclasificar_alumnos(ahora=self.ahora), 0)
        self.assertEqual(HistorialEstadoAlumno.objects.count(), 1)

    def test_usa_el_porcentaje_guardado_sin_tocarlo(self):
        Estado.objects.filter(pk=self.n3.pk).update(umbral_minimo=92)
        reclasificar_alumnos(ahora=self.ahora)
        self.assertEqual(EstadoAlumno.objects.get(alumno=self.c).porcentaje_asistencia, 90)

    def test_un_periodo_terminado_no_se_toca(self):
        viejo = self._periodo(self.hoy.year - 1, termina=self.hoy - UN_DIA)
        curso_viejo = Curso.objects.create(periodo=viejo, nivel=1, grupo="A")
        antiguo = self._alumno(5, 80, periodo=viejo, curso=curso_viejo)
        Estado.objects.filter(pk=self.n2.pk).update(umbral_minimo=82)
        reclasificar_alumnos(ahora=self.ahora)
        self.assertEqual(self._nivel_del(antiguo, viejo), self.n2)
        self.assertEqual(self._nivel_del(self.b), self.n1)  # el del período vigente sí se movió

    def test_un_periodo_que_termina_hoy_se_reclasifica(self):
        termina_hoy = self._periodo(self.hoy.year - 1, termina=self.hoy)
        curso = Curso.objects.create(periodo=termina_hoy, nivel=1, grupo="B")
        alumno = self._alumno(6, 80, periodo=termina_hoy, curso=curso)
        Estado.objects.filter(pk=self.n2.pk).update(umbral_minimo=82)
        reclasificar_alumnos(ahora=self.ahora)
        self.assertEqual(self._nivel_del(alumno, termina_hoy), self.n1)

    def test_sin_niveles_no_hace_nada(self):
        EstadoAlumno.objects.all().delete()
        HistorialEstadoAlumno.objects.all().delete()
        Alerta.objects.all().delete()
        Estado.objects.all().delete()
        self.assertEqual(reclasificar_alumnos(ahora=self.ahora), 0)


class EfectoDeGuardarEnLosAlumnosTests(ReclasificacionBase):
    def test_subir_un_umbral_mueve_al_alumno_y_le_abre_la_alerta_del_nivel_nuevo(self):
        self._guardar(lambda c: self._nivel_de(c, self.n3).update(desde=92))
        self.assertEqual(self._nivel_del(self.c), self.n2)
        alerta = self._vigente(self.c)
        self.assertEqual(alerta.estado, self.n2)
        self.assertFalse(alerta.revisada)
        # Los demás siguen igual.
        self.assertEqual([self._nivel_del(x) for x in (self.a, self.b, self.d)], [self.n1, self.n2, self.n4])
        self.assertEqual(HistorialEstadoAlumno.objects.filter(alumno=self.c).count(), 1)
        self.assertFalse(HistorialEstadoAlumno.objects.filter(alumno=self.a).exists())

    def test_pasar_entre_dos_niveles_que_emiten_cierra_la_alerta_y_abre_otra(self):
        anterior = self._vigente(self.b)
        self._guardar(lambda c: self._nivel_de(c, self.n2).update(desde=82))
        self.assertEqual(self._nivel_del(self.b), self.n1)
        anterior.refresh_from_db()
        self.assertIsNotNone(anterior.fecha_cierre)
        self.assertEqual(anterior.motivo_cierre, MOTIVO_CAMBIO_ESTADO)
        self.assertEqual(self._vigente(self.b).estado, self.n1)

    def test_pasar_a_un_nivel_que_no_emite_cierra_la_alerta_aunque_este_revisada(self):
        Alerta.objects.filter(pk=self._vigente(self.b).pk).update(revisada=True)
        anterior = self._vigente(self.b)

        def cambiar(config):
            config["niveles"].insert(2, _nivel(-1, "Intermedio", 78, "rosa", False))

        self._guardar(cambiar)
        self.assertEqual(self._nivel_del(self.b).nombre, "Intermedio")
        anterior.refresh_from_db()
        self.assertEqual(anterior.motivo_cierre, MOTIVO_RECUPERADO)
        self.assertIsNone(self._vigente(self.b))

    def test_un_nivel_nuevo_recibe_a_los_alumnos_de_su_tramo(self):
        self._guardar(lambda c: c["niveles"].insert(3, _nivel(-1, "Alto", 90, "violeta", False)))
        self.assertEqual(self._nivel_del(self.c).nombre, "Alto")
        self.assertEqual(self._nivel_del(self.d), self.n4)

    def test_apagar_emite_alerta_no_cierra_las_alertas_vigentes(self):
        alerta = self._vigente(self.b)
        self._guardar(lambda c: self._nivel_de(c, self.n2).update(emite_alerta=False))
        self.assertFalse(self._recargar(self.n2).es_no_ideal)
        self.assertEqual(self._nivel_del(self.b), self.n2)
        alerta.refresh_from_db()
        self.assertIsNone(alerta.fecha_cierre)
        self.assertEqual(self._roles_de(self.n2), set())
        # La alerta del otro nivel que emite tampoco se toca.
        self.assertIsNotNone(self._vigente(self.a))

    def test_encender_emite_alerta_crea_las_alertas_de_quienes_ya_estan_en_ese_nivel(self):
        self.assertIsNone(self._vigente(self.c))
        self._guardar(lambda c: self._nivel_de(c, self.n3).update(emite_alerta=True))
        alerta = self._vigente(self.c)
        self.assertEqual(alerta.estado, self.n3)
        self.assertIsNone(self._vigente(self.d))  # el de arriba sigue sin emitir

    def test_eliminar_un_nivel_sin_alumnos_no_mueve_a_nadie(self):
        EstadoAlumno.objects.filter(alumno=self.d).delete()
        self._guardar(lambda c: c.__setitem__("niveles", c["niveles"][:3]))
        self.assertFalse(HistorialEstadoAlumno.objects.exists())

    def test_cambiar_solo_la_meta_no_reclasifica_ni_toca_alertas(self):
        antes = list(Alerta.objects.values_list("pk", "estado_id", "fecha_cierre"))
        self._guardar(lambda c: c.__setitem__("meta", 60))
        self.assertEqual(list(Alerta.objects.values_list("pk", "estado_id", "fecha_cierre")), antes)
        self.assertFalse(HistorialEstadoAlumno.objects.exists())

    def test_los_cambios_de_alumnos_y_de_niveles_van_en_la_misma_transaccion(self):
        with mock.patch.object(servicio, "reconciliar_alertas", side_effect=RuntimeError("falla")):
            with self.assertRaises(RuntimeError):
                self._guardar(lambda c: self._nivel_de(c, self.n3).update(desde=92))
        self.assertEqual(self._nivel_del(self.c), self.n3)
        self.assertEqual(self._recargar(self.n3).umbral_minimo, 85)
        self.assertFalse(HistorialEstadoAlumno.objects.exists())


# ---------------------------------------------------------------------
# Permiso, página y endpoint
# ---------------------------------------------------------------------

class PermisoTests(ConfigBase):
    def test_el_permiso_existe_tras_migrar(self):
        self.assertTrue(Permiso.objects.filter(codigo=servicio.PERMISO_CONFIGURAR).exists())

    def test_sin_funcionario_no_puede(self):
        self.assertFalse(puede_configurar(None))


class VistaBase(ConfigBase):
    def setUp(self):
        super().setUp()
        self.cargo = Cargo.objects.create(nombre="Cargo de prueba")
        permiso = Permiso.objects.get_or_create(
            codigo=servicio.PERMISO_CONFIGURAR, defaults={"nombre": "Configurar umbrales"},
        )[0]
        self.rol_con_permiso = Rol.objects.create(nombre="Con permiso", alcance=Rol.ALCANCE_TODOS)
        RolPermiso.objects.create(rol=self.rol_con_permiso, permiso=permiso)
        self.rol_sin_permiso = Rol.objects.create(nombre="Sin permiso", alcance=Rol.ALCANCE_TODOS)
        self.funcionario = Funcionario.objects.create(
            cargo=self.cargo, rut="9-9", nombre="Quien configura", email=CORREO,
        )
        self.cuenta = Cuenta.objects.create(funcionario=self.funcionario, rol=self.rol_con_permiso, activo=True)
        autenticar_funcionario(self.client, self.funcionario)

    def _quitar_permiso(self):
        Cuenta.objects.filter(pk=self.cuenta.pk).update(rol=self.rol_sin_permiso)

    def _url(self):
        return reverse("alertas_configuracion_guardar")

    def _post(self, cuerpo, **extra):
        return self.client.post(self._url(), data=json.dumps(cuerpo), content_type="application/json", **extra)

    def _assert_error(self, respuesta, estado, codigo):
        self.assertEqual(respuesta.status_code, estado)
        self.assertEqual(respuesta["Content-Type"], "application/json")
        self.assertEqual(respuesta.json()["error"], codigo)
        self.assertFalse(respuesta.json()["ok"])


class PaginaConfiguracionTests(VistaBase):
    def _get(self):
        return self.client.get(reverse("alertas_configuracion"))

    def test_el_enlace_a_configuracion_en_alertas_exige_permiso(self):
        self._quitar_permiso()
        respuesta = self.client.get(reverse("alertas"))
        self.assertNotContains(respuesta, f'href="{reverse("alertas_configuracion")}"')

    def test_el_enlace_a_configuracion_en_alertas_se_muestra_con_permiso(self):
        respuesta = self.client.get(reverse("alertas"))
        self.assertContains(respuesta, f'href="{reverse("alertas_configuracion")}"')

    def test_con_permiso_muestra_la_configuracion_guardada(self):
        respuesta = self._get()
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["datos_config"], datos_config())
        self.assertContains(respuesta, 'id="datos-config-alertas"')
        self.assertContains(respuesta, "Nivel 2")

    def test_no_muestra_los_datos_de_prueba(self):
        self.assertNotContains(self._get(), "direccion@lsmb.cl")
        self.assertFalse(hasattr(vistas, "CONFIG_PRUEBA"))
        self.assertFalse(hasattr(vistas, "CATALOGO_PRUEBA"))

    def test_la_pagina_trae_la_url_del_guardado(self):
        # El JS la lee de data-url-guardar: no la tiene escrita.
        self.assertContains(self._get(), 'data-url-guardar="%s"' % reverse("alertas_configuracion_guardar"))

    def test_el_js_guarda_de_verdad(self):
        # Sin errores ni datos simulados: manda el config a la URL de la plantilla con la cabecera CSRF.
        js = (Path(__file__).resolve().parent / "static/alertas/js/configuracion.js").read_text(encoding="utf-8")
        for resto in ("simular_error", "Error simulado", "CONFIG_PRUEBA", "CATALOGO_PRUEBA"):
            self.assertNotIn(resto, js)
        for pieza in ("fetch(url", "urlGuardar", "X-CSRFToken", "csrftoken"):
            self.assertIn(pieza, js)

    def test_siembra_la_cookie_csrf(self):
        # La página no tiene <form>: sin esto el guardado no tendría de dónde leer el token.
        self.assertIn("csrftoken", self._get().cookies)

    def test_la_cookie_csrf_no_depende_de_la_campana_de_la_navbar(self):
        # Hoy la campana también pide el token al dibujarse; si dejara de hacerlo, la página igual debe sembrarlo.
        with mock.patch("alertas.templatetags.campana_alertas.get_token", return_value=""):
            self.assertIn("csrftoken", self._get().cookies)

    def test_sin_permiso_responde_403_y_no_entrega_la_configuracion(self):
        self._quitar_permiso()
        respuesta = self._get()
        self.assertEqual(respuesta.status_code, 403)
        self.assertNotContains(respuesta, "Nivel 2", status_code=403)

    def test_con_la_cuenta_inactiva_cierra_la_sesion_y_redirige_al_login(self):
        Cuenta.objects.filter(pk=self.cuenta.pk).update(activo=False)
        respuesta = self._get()
        self.assertEqual(respuesta.status_code, 302)
        self.assertTrue(respuesta["Location"].startswith(reverse("login")))

    def test_sin_sesion_redirige_al_login(self):
        self.client.logout()
        respuesta = self._get()
        self.assertEqual(respuesta.status_code, 302)
        self.assertTrue(respuesta["Location"].startswith(reverse("login")))


class GuardarEndpointTests(VistaBase):
    def test_guarda_y_devuelve_la_configuracion(self):
        config = self._config()
        self._nivel_de(config, self.n2)["desde"] = 70
        config["meta"] = 80
        respuesta = self._post(config)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta["Content-Type"], "application/json")
        cuerpo = respuesta.json()
        self.assertTrue(cuerpo["ok"])
        self.assertEqual(cuerpo["config"], serializar_config())
        self.assertEqual(cuerpo["config"]["meta"], 80)
        self.assertEqual(self._recargar(self.n2).umbral_minimo, 70)

    def test_el_tipo_mensual_y_la_ventana_hacen_el_viaje_de_ida_y_vuelta(self):
        config = self._config()
        config["frecuencia"] = {"modo": "mensual", "dia_semana": 1, "mensual_tipo": "ultimo_habil", "dia_mes": 1}
        config["periodo"] = {"desde": "2026-03-02", "hasta": ""}
        cuerpo = self._post(config).json()
        self.assertTrue(cuerpo["ok"])
        self.assertEqual(cuerpo["config"]["frecuencia"]["mensual_tipo"], "ultimo_habil")
        self.assertEqual(cuerpo["config"]["periodo"], {"desde": "2026-03-02", "hasta": None})
        general = ConfigGeneral.obtener()
        self.assertEqual((general.mensual_tipo, general.periodo_envio_desde, general.periodo_envio_hasta),
                         ("ultimo_habil", datetime.date(2026, 3, 2), None))
        # La página vuelve a mostrar lo guardado.
        self.assertEqual(self.client.get(reverse("alertas_configuracion")).context["datos_config"]["config"],
                         cuerpo["config"])

    def test_una_ventana_al_reves_no_guarda_nada(self):
        config = self._config()
        config["meta"] = 80
        config["periodo"] = {"desde": "2026-12-18", "hasta": "2026-03-02"}
        respuesta = self._post(config)
        self.assertEqual(respuesta.status_code, 400)
        general = ConfigGeneral.obtener()
        self.assertEqual((general.meta_asistencia, general.periodo_envio_desde, general.periodo_envio_hasta), (90, None, None))

    def test_un_nivel_nuevo_vuelve_con_su_id_real(self):
        config = self._config()
        config["niveles"].append(_nivel(-1, "Cumbre", 99, "turquesa", False))
        cuerpo = self._post(config).json()
        self.assertTrue(cuerpo["ok"])
        ids = [n["id"] for n in cuerpo["config"]["niveles"]]
        self.assertTrue(all(i > 0 for i in ids))
        self.assertEqual(Estado.objects.get(nombre="Cumbre").pk, ids[-1])

    def test_solo_acepta_post(self):
        respuesta = self.client.get(self._url())
        self._assert_error(respuesta, 405, "metodo_no_permitido")
        self.assertEqual(respuesta["Allow"], "POST")

    def test_sin_sesion_responde_401_en_json_y_no_redirige(self):
        self.client.logout()
        self._assert_error(self._post(self._config()), 401, "sin_funcionario")

    def test_con_la_cuenta_inactiva_responde_401(self):
        Cuenta.objects.filter(pk=self.cuenta.pk).update(activo=False)
        self._assert_error(self._post(self._config()), 401, "sin_funcionario")

    def test_sin_permiso_responde_403_y_no_guarda(self):
        self._quitar_permiso()
        config = self._config()
        config["meta"] = 10
        self._assert_error(self._post(config), 403, "sin_permiso")
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)

    def test_json_mal_formado_responde_400(self):
        for cuerpo in ("{mal", "", "[]", "3", "null"):
            with self.subTest(cuerpo=cuerpo):
                respuesta = self.client.post(self._url(), data=cuerpo, content_type="application/json")
                self._assert_error(respuesta, 400, "solicitud_invalida")

    def test_otro_tipo_de_contenido_responde_400(self):
        respuesta = self.client.post(self._url(), data={"meta": 80})
        self._assert_error(respuesta, 400, "solicitud_invalida")
        # Un JSON válido con otro Content-Type tampoco se acepta, y no guarda nada.
        config = self._config()
        config["meta"] = 10
        respuesta = self.client.post(self._url(), data=json.dumps(config), content_type="text/plain")
        self._assert_error(respuesta, 400, "solicitud_invalida")
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)

    def test_datos_invalidos_responde_400_con_el_detalle(self):
        config = self._config()
        config["niveles"][1]["desde"] = 0
        config["meta"] = 10
        respuesta = self._post(config)
        self._assert_error(respuesta, 400, "datos_invalidos")
        detalle = respuesta.json()["detalle"]
        self.assertEqual(detalle["campo"], "niveles[1].desde")
        self.assertTrue(detalle["mensaje"])
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)

    def test_un_nivel_o_rol_que_no_existe_responde_400(self):
        config = self._config()
        config["niveles"][0]["id"] = 99999
        respuesta = self._post(config)
        self._assert_error(respuesta, 400, "datos_invalidos")
        self.assertEqual(respuesta.json()["detalle"]["campo"], "niveles[0].id")

    def test_un_nivel_en_uso_responde_409_con_los_niveles(self):
        periodo = PeriodoAcademico.objects.create(
            anio=self.hoy.year, fecha_inicio=self.hoy - 60 * UN_DIA, fecha_fin=self.hoy + 60 * UN_DIA,
        )
        alumno = Alumno.objects.create(nombre="Alumno", rut="11111111-1")
        EstadoAlumno.objects.create(alumno=alumno, periodo=periodo, estado=self.n4, porcentaje_asistencia=97)
        config = self._config()
        config["niveles"] = [n for n in config["niveles"] if n["id"] != self.n4.pk]
        config["meta"] = 10
        respuesta = self._post(config)
        self._assert_error(respuesta, 409, "nivel_en_uso")
        self.assertEqual(respuesta.json()["detalle"], {"niveles": [{"id": self.n4.pk, "nombre": "Nivel 4"}]})
        self.assertTrue(Estado.objects.filter(pk=self.n4.pk).exists())
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)

    def test_orden_de_las_verificaciones(self):
        # Método antes que funcionario.
        self.client.logout()
        self._assert_error(self.client.get(self._url()), 405, "metodo_no_permitido")
        # Funcionario antes que permiso.
        self._assert_error(self._post("{mal"), 401, "sin_funcionario")
        autenticar_funcionario(self.client, self.funcionario)
        # Permiso antes que cuerpo.
        self._quitar_permiso()
        respuesta = self.client.post(self._url(), data="{mal", content_type="application/json")
        self._assert_error(respuesta, 403, "sin_permiso")

    def test_el_middleware_csrf_esta_activo(self):
        cliente = Client(enforce_csrf_checks=True)
        autenticar_funcionario(cliente, self.funcionario)
        respuesta = cliente.post(self._url(), data=json.dumps(self._config()), content_type="application/json")
        self.assertEqual(respuesta.status_code, 403)
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 90)

    def test_el_token_de_la_cookie_sirve_para_guardar(self):
        cliente = Client(enforce_csrf_checks=True)
        autenticar_funcionario(cliente, self.funcionario)
        token = cliente.get(reverse("alertas_configuracion")).cookies["csrftoken"].value
        config = self._config()
        config["meta"] = 66
        respuesta = cliente.post(
            self._url(), data=json.dumps(config), content_type="application/json", HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(ConfigGeneral.obtener().meta_asistencia, 66)


# ---------------------------------------------------------------------
# Independencia y refactor
# ---------------------------------------------------------------------

class ClasificadorTests(SimpleTestCase):
    def test_asistencia_sigue_exportando_el_mismo_clasificador(self):
        self.assertIs(asistencia_service.clasificar_asistencia, servicio_niveles.clasificar_asistencia)


class IndependenciaTests(SimpleTestCase):
    """Lo nuevo no importa de monitoreo ni de asistencia, ni nombra roles o estados."""

    def _codigos(self):
        return {
            "configuracion_service": Path(servicio.__file__).read_text(encoding="utf-8"),
            "reclasificacion": Path(reclasificacion.__file__).read_text(encoding="utf-8"),
            "views/configuracion": Path(vistas.__file__).read_text(encoding="utf-8"),
        }

    def test_no_importan_de_monitoreo_ni_asistencia(self):
        for modulo, codigo in self._codigos().items():
            for app in ("monitoreo", "asistencia"):
                with self.subTest(modulo=modulo, app=app):
                    self.assertIsNone(re.search(rf"^\s*(from|import)\s+{app}\b", codigo, re.MULTILINE))

    def test_no_nombran_roles_ni_estados(self):
        for modulo, codigo in self._codigos().items():
            for nombre in (
                "asistente social", "trabajadora social", "rector", "inspector", "profesor jefe",
                "óptimo", "adecuado", "atención", "crítico",
            ):
                with self.subTest(modulo=modulo, nombre=nombre):
                    self.assertNotIn(nombre, codigo.lower())
