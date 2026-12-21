"""Configuración de alertas (H15): lo que muestra y lo que guarda la página de configuración.

El contrato con el front está en claude/CONTRATO_ALERTAS_CONFIG.md. Este módulo:
- arma el dict `config` y el `catalogo` que recibe la página (datos_config);
- valida el `config` que llega al guardar (validar_forma, sin tocar la base de datos);
- lo aplica en una sola transacción (guardar_config): niveles (Estado), a qué roles se notifica en cada uno
  (EstadoNotificaRol) y la configuración general (ConfigGeneral). Si cambia algún umbral o algún nivel (agregado,
  quitado, o que emite alerta o deja de emitir), reclasifica a los alumnos y reconcilia las alertas.

Lo que todavía no se guarda:
- Destinatarios generales y funcionarios de "notificar a": si llegan con contenido se rechazan (ConfigInvalida), no
  se ignoran en silencio. El front los oculta y los envía vacíos.

El `periodo` es la ventana de los envíos programados (ConfigGeneral.periodo_envio_desde/hasta, vacío = sin límite) y
`frecuencia.mensual_tipo` dice cómo se elige el día del envío mensual. Como el `config` es el estado completo, si
`periodo` no viene se entiende que no hay ventana.

Reglas que conviene recordar:
- Los niveles que ya no vienen en `niveles` se eliminan, salvo que tengan alumnos, historial o alertas
  (NivelEnUso): como el historial no se borra, un nivel que alguna vez se usó no se puede quitar.
- `notificar.roles` solo se guarda si el nivel emite alerta.
- Apagar "emite alerta" no cierra las alertas vigentes de ese nivel (regla de alertas_service): se cierran cuando
  el alumno cambia de nivel.
- Nada de esto nombra roles ni niveles concretos: el orden y la gravedad salen de los umbrales.
"""
import datetime
import re
from decimal import Decimal

from django.db import transaction
from django.db.models import ProtectedError

from alertas.models import ConfigGeneral, Estado, EstadoNotificaRol, Funcionario, Rol
from alertas.queries.alcance_queries import tiene_permiso
from alertas.services.alertas_service import reconciliar_alertas
from alertas.services.reclasificacion import reclasificar_alumnos

PERMISO_CONFIGURAR = "configurar_umbrales"

MIN_NIVELES = 2
MAX_NIVELES = 8
MAX_NOMBRE = Estado._meta.get_field("nombre").max_length
COLORES = {valor for valor, _ in Estado.COLORES}
MODOS = {valor for valor, _ in ConfigGeneral.MODOS}
MENSUAL_TIPOS = {valor for valor, _ in ConfigGeneral.MENSUALES}

# Nombre provisorio para que dos niveles puedan intercambiar el suyo en un mismo guardado (Estado.nombre es único).
PREFIJO_TEMPORAL = "~tmp~"

SIN_SOPORTE = "Todavía no se puede configurar."


class ConfigInvalida(Exception):
    """El `config` recibido no cumple el contrato. `campo` es la ruta del dato (por ejemplo niveles[1].desde)."""

    def __init__(self, campo, mensaje):
        super().__init__(f"{campo}: {mensaje}")
        self.campo = campo
        self.mensaje = mensaje


class NivelEnUso(Exception):
    """Se quitó un nivel que tiene alumnos, historial o alertas. `niveles` es una lista de {"id", "nombre"}."""

    def __init__(self, niveles):
        super().__init__("Hay niveles que no se pueden eliminar: " + ", ".join(n["nombre"] for n in niveles))
        self.niveles = niveles


# ---------------------------------------------------------------------
# Permiso
# ---------------------------------------------------------------------

def puede_configurar(funcionario):
    """True si el funcionario tiene acceso al sistema y su rol tiene el permiso de configurar umbrales."""
    return funcionario is not None and tiene_permiso(funcionario, PERMISO_CONFIGURAR)


# ---------------------------------------------------------------------
# Lo que recibe la página
# ---------------------------------------------------------------------

def _como_numero(umbral):
    """El umbral como entero si lo es (el front maneja enteros); si no, como decimal."""
    return int(umbral) if umbral == umbral.to_integral_value() else float(umbral)


def serializar_config():
    """El `config` del contrato con lo guardado hoy. Los niveles van ordenados por umbral, de menor a mayor."""
    general = ConfigGeneral.obtener()
    niveles = Estado.objects.order_by("umbral_minimo", "pk").prefetch_related("roles_notificados")
    return {
        "periodo": {
            "desde": general.periodo_envio_desde.isoformat() if general.periodo_envio_desde else None,
            "hasta": general.periodo_envio_hasta.isoformat() if general.periodo_envio_hasta else None,
        },
        "destinatarios": {"roles": [], "funcionarios": [], "correos": []},
        "frecuencia": {
            "modo": general.modo,
            "dia_semana": general.dia_semana_envio,
            "mensual_tipo": general.mensual_tipo,
            "dia_mes": general.dia_mes_envio,
        },
        "meta": general.meta_asistencia,
        "niveles": [
            {
                "id": nivel.pk,
                "nombre": nivel.nombre,
                "desde": _como_numero(nivel.umbral_minimo),
                "color": nivel.color,
                "emite_alerta": nivel.es_no_ideal,
                # Un nivel que no emite alerta no notifica a nadie, aunque queden filas sueltas.
                "notificar": {
                    "roles": sorted(r.rol_id for r in nivel.roles_notificados.all()) if nivel.es_no_ideal else [],
                    "funcionarios": [],
                },
            }
            for nivel in niveles
        ],
    }


def catalogo():
    """Roles y funcionarios activos que ofrece la página (solo lectura)."""
    return {
        "roles": [{"id": rol.pk, "nombre": rol.nombre} for rol in Rol.objects.order_by("nombre", "pk")],
        "funcionarios": [
            {"id": f.pk, "nombre": f.nombre, "cargo": f.cargo.nombre}
            for f in Funcionario.objects.filter(activo=True).select_related("cargo").order_by("nombre", "pk")
        ],
    }


def datos_config():
    """Lo que la vista entrega al template como `datos_config`."""
    return {"config": serializar_config(), "catalogo": catalogo()}


# ---------------------------------------------------------------------
# Validación del `config` que llega
# ---------------------------------------------------------------------

def _es_entero(valor):
    return isinstance(valor, int) and not isinstance(valor, bool)


def _objeto(valor, campo):
    if not isinstance(valor, dict):
        raise ConfigInvalida(campo, "Debe ser un objeto.")
    return valor


def _lista(valor, campo):
    if not isinstance(valor, list):
        raise ConfigInvalida(campo, "Debe ser una lista.")
    return valor


def _requerido(objeto, clave, ruta):
    if clave not in objeto:
        raise ConfigInvalida(f"{ruta}.{clave}" if ruta else clave, "Falta este dato.")
    return objeto[clave]


def _entero_entre(valor, campo, minimo, maximo):
    if not _es_entero(valor) or not minimo <= valor <= maximo:
        raise ConfigInvalida(campo, f"Debe ser un entero entre {minimo} y {maximo}.")
    return valor


def _fecha(valor, campo):
    if valor is None or valor == "":
        return None
    if not isinstance(valor, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", valor):
        raise ConfigInvalida(campo, "Debe ser una fecha con formato AAAA-MM-DD.")
    try:
        return datetime.date.fromisoformat(valor)
    except ValueError:
        raise ConfigInvalida(campo, "La fecha no existe.") from None


def _validar_periodo(datos):
    periodo = datos.get("periodo")
    periodo = {} if periodo is None else _objeto(periodo, "periodo")
    desde = _fecha(periodo.get("desde"), "periodo.desde")
    hasta = _fecha(periodo.get("hasta"), "periodo.hasta")
    if desde and hasta and desde > hasta:
        raise ConfigInvalida("periodo.hasta", "No puede ser anterior a la fecha de inicio.")
    return {"desde": desde, "hasta": hasta}


def _validar_sin_destinatarios(datos):
    destinatarios = datos.get("destinatarios")
    if destinatarios is None:
        return
    destinatarios = _objeto(destinatarios, "destinatarios")
    for clave in ("roles", "funcionarios", "correos"):
        campo = f"destinatarios.{clave}"
        if _lista(destinatarios.get(clave, []), campo):
            raise ConfigInvalida(campo, SIN_SOPORTE)


def _validar_frecuencia(datos):
    frecuencia = _objeto(_requerido(datos, "frecuencia", ""), "frecuencia")
    modo = _requerido(frecuencia, "modo", "frecuencia")
    if modo not in MODOS:
        raise ConfigInvalida("frecuencia.modo", "Debe ser diario, semanal o mensual.")
    dia_semana = _entero_entre(_requerido(frecuencia, "dia_semana", "frecuencia"), "frecuencia.dia_semana", 1, 7)
    mensual_tipo = _requerido(frecuencia, "mensual_tipo", "frecuencia")
    if mensual_tipo not in MENSUAL_TIPOS:
        raise ConfigInvalida("frecuencia.mensual_tipo", "Debe ser primer_habil, ultimo_habil o dia_mes.")
    dia_mes = _entero_entre(_requerido(frecuencia, "dia_mes", "frecuencia"), "frecuencia.dia_mes", 1, 31)
    return {"modo": modo, "dia_semana": dia_semana, "mensual_tipo": mensual_tipo, "dia_mes": dia_mes}


def _ids_de_roles(valor, campo):
    ids = _lista(valor, campo)
    if not all(_es_entero(i) and i > 0 for i in ids):
        raise ConfigInvalida(campo, "Debe ser una lista de ids.")
    if len(set(ids)) != len(ids):
        raise ConfigInvalida(campo, "Tiene ids repetidos.")
    return list(ids)


def _validar_nivel(nivel, i):
    ruta = f"niveles[{i}]"
    nivel = _objeto(nivel, ruta)

    id_ = _requerido(nivel, "id", ruta)
    if not _es_entero(id_) or id_ == 0:
        raise ConfigInvalida(f"{ruta}.id", "Debe ser el id de un nivel o un número negativo si es nuevo.")

    nombre = _requerido(nivel, "nombre", ruta)
    if not isinstance(nombre, str):
        raise ConfigInvalida(f"{ruta}.nombre", "Debe ser un texto.")
    nombre = nombre.strip()
    if not nombre:
        raise ConfigInvalida(f"{ruta}.nombre", "No puede estar vacío.")
    if len(nombre) > MAX_NOMBRE:
        raise ConfigInvalida(f"{ruta}.nombre", f"Máximo {MAX_NOMBRE} caracteres.")

    desde = _entero_entre(_requerido(nivel, "desde", ruta), f"{ruta}.desde", 0, 99)

    color = _requerido(nivel, "color", ruta)
    if color not in COLORES:
        raise ConfigInvalida(f"{ruta}.color", "Color desconocido.")

    emite_alerta = _requerido(nivel, "emite_alerta", ruta)
    if not isinstance(emite_alerta, bool):
        raise ConfigInvalida(f"{ruta}.emite_alerta", "Debe ser verdadero o falso.")

    notificar = _objeto(_requerido(nivel, "notificar", ruta), f"{ruta}.notificar")
    roles = _ids_de_roles(_requerido(notificar, "roles", f"{ruta}.notificar"), f"{ruta}.notificar.roles")
    if _lista(notificar.get("funcionarios", []), f"{ruta}.notificar.funcionarios"):
        raise ConfigInvalida(f"{ruta}.notificar.funcionarios", SIN_SOPORTE)

    return {
        "id": id_, "nombre": nombre, "desde": desde, "color": color,
        "emite_alerta": emite_alerta, "roles": roles,
    }


def _validar_niveles(datos):
    lista = _lista(_requerido(datos, "niveles", ""), "niveles")
    if not MIN_NIVELES <= len(lista) <= MAX_NIVELES:
        raise ConfigInvalida("niveles", f"Debe haber entre {MIN_NIVELES} y {MAX_NIVELES} niveles.")
    niveles = [_validar_nivel(nivel, i) for i, nivel in enumerate(lista)]

    ids, nombres = set(), set()
    for i, nivel in enumerate(niveles):
        if nivel["id"] in ids:
            raise ConfigInvalida(f"niveles[{i}].id", "El id está repetido.")
        ids.add(nivel["id"])
        clave = nivel["nombre"].casefold()
        if clave in nombres:
            raise ConfigInvalida(f"niveles[{i}].nombre", "Ya hay otro nivel con ese nombre.")
        nombres.add(clave)
        if i == 0 and nivel["desde"] != 0:
            raise ConfigInvalida("niveles[0].desde", "El primer nivel debe empezar en 0.")
        if i > 0 and nivel["desde"] <= niveles[i - 1]["desde"]:
            raise ConfigInvalida(f"niveles[{i}].desde", "Debe ser mayor que el nivel anterior.")
    return niveles


def validar_forma(datos):
    """Valida el `config` recibido y lo devuelve normalizado; ConfigInvalida con el primer problema que encuentre.

    No consulta la base de datos: que los ids de niveles y de roles existan se verifica al guardar.
    Normaliza los nombres (sin espacios en los bordes), las fechas (date o None) y los roles de cada nivel.
    """
    datos = _objeto(datos, "config")
    periodo = _validar_periodo(datos)
    _validar_sin_destinatarios(datos)
    frecuencia = _validar_frecuencia(datos)
    meta = _entero_entre(_requerido(datos, "meta", ""), "meta", 0, 100)
    niveles = _validar_niveles(datos)
    return {"periodo": periodo, "frecuencia": frecuencia, "meta": meta, "niveles": niveles}


# ---------------------------------------------------------------------
# Guardado
# ---------------------------------------------------------------------

def _verificar_existencia(niveles, existentes):
    for i, nivel in enumerate(niveles):
        if nivel["id"] > 0 and nivel["id"] not in existentes:
            raise ConfigInvalida(f"niveles[{i}].id", "El nivel no existe.")
    pedidos = {rol for nivel in niveles for rol in nivel["roles"]}
    conocidos = set(Rol.objects.filter(pk__in=pedidos).values_list("pk", flat=True))
    for i, nivel in enumerate(niveles):
        if any(rol not in conocidos for rol in nivel["roles"]):
            raise ConfigInvalida(f"niveles[{i}].notificar.roles", "Algún rol no existe.")


def _en_uso(estado):
    return (
        estado.estados_alumno.exists()
        or estado.cambios_nuevos.exists()
        or estado.cambios_anteriores.exists()
        or estado.alertas.exists()
    )


def _verificar_quitados(quitados):
    en_uso = [{"id": e.pk, "nombre": e.nombre} for e in quitados if _en_uso(e)]
    if en_uso:
        raise NivelEnUso(en_uso)


def _cambian_los_niveles(niveles, existentes, quitados):
    """True si cambió algo que obliga a reclasificar: un umbral, si emite alerta, o qué niveles hay."""
    if quitados or any(nivel["id"] < 0 for nivel in niveles):
        return True
    return any(
        Decimal(nivel["desde"]) != existentes[nivel["id"]].umbral_minimo
        or nivel["emite_alerta"] != existentes[nivel["id"]].es_no_ideal
        for nivel in niveles
    )


def _guardar_roles(estado, roles):
    """Deja exactamente `roles` como los roles que se notifican en `estado`."""
    deseados = set(roles)
    actuales = dict(EstadoNotificaRol.objects.filter(estado=estado).values_list("rol_id", "pk"))
    sobran = [pk for rol, pk in actuales.items() if rol not in deseados]
    if sobran:
        EstadoNotificaRol.objects.filter(pk__in=sobran).delete()
    EstadoNotificaRol.objects.bulk_create(
        [EstadoNotificaRol(estado=estado, rol_id=rol) for rol in sorted(deseados - actuales.keys())]
    )


def _aplicar_niveles(niveles, existentes, quitados):
    for estado in quitados:
        try:
            estado.delete()  # sus filas de EstadoNotificaRol se van en cascada
        except ProtectedError:
            raise NivelEnUso([{"id": estado.pk, "nombre": estado.nombre}]) from None

    # Estado.nombre es único: primero se liberan los nombres que cambian, así dos niveles pueden intercambiarlos.
    for nivel in niveles:
        if nivel["id"] > 0 and existentes[nivel["id"]].nombre != nivel["nombre"]:
            Estado.objects.filter(pk=nivel["id"]).update(nombre=f"{PREFIJO_TEMPORAL}{nivel['id']}")

    for nivel in niveles:
        campos = {
            "nombre": nivel["nombre"], "umbral_minimo": nivel["desde"],
            "color": nivel["color"], "es_no_ideal": nivel["emite_alerta"],
        }
        if nivel["id"] > 0:
            estado = existentes[nivel["id"]]
            for campo, valor in campos.items():
                setattr(estado, campo, valor)
            estado.save(update_fields=list(campos))
        else:
            estado = Estado.objects.create(**campos)
        _guardar_roles(estado, nivel["roles"] if nivel["emite_alerta"] else [])


def _aplicar_general(general, config):
    frecuencia = config["frecuencia"]
    general.modo = frecuencia["modo"]
    general.dia_semana_envio = frecuencia["dia_semana"]
    general.dia_mes_envio = frecuencia["dia_mes"]
    general.mensual_tipo = frecuencia["mensual_tipo"]
    general.periodo_envio_desde = config["periodo"]["desde"]
    general.periodo_envio_hasta = config["periodo"]["hasta"]
    general.meta_asistencia = config["meta"]
    # `activa` y `hora_envio` no están en la pantalla: se conservan.
    general.save(update_fields=[
        "modo", "dia_semana_envio", "dia_mes_envio", "mensual_tipo",
        "periodo_envio_desde", "periodo_envio_hasta", "meta_asistencia",
    ])


def guardar_config(datos, ahora=None):
    """Valida `datos` (el `config` del contrato), lo guarda todo en una transacción y devuelve el `config` guardado.

    Levanta ConfigInvalida si no cumple el contrato (o si un nivel o un rol no existe) y NivelEnUso si se quitó un
    nivel que no se puede eliminar; en ambos casos no se guarda nada. Los ids negativos son niveles nuevos: la
    respuesta trae los ids reales.

    Si cambió algún umbral, algún nivel o si un nivel emite alerta, reclasifica a los alumnos de los períodos que
    no han terminado y reconcilia las alertas, dentro de la misma transacción (si algo falla, se revierte todo).
    Guardar solo la meta, la frecuencia, nombres, colores o roles no toca a los alumnos. `ahora` (por defecto
    timezone.now()) define "hoy" para esas dos operaciones.
    """
    config = validar_forma(datos)
    niveles = config["niveles"]
    with transaction.atomic():
        ConfigGeneral.obtener()
        # Con el bloqueo, dos guardados al mismo tiempo se hacen uno tras otro; gana el último.
        general = ConfigGeneral.objects.select_for_update().get(pk=1)
        existentes = {estado.pk: estado for estado in Estado.objects.select_for_update()}

        _verificar_existencia(niveles, existentes)
        conservados = {nivel["id"] for nivel in niveles}
        quitados = [estado for pk, estado in existentes.items() if pk not in conservados]
        _verificar_quitados(quitados)

        reclasificar = _cambian_los_niveles(niveles, existentes, quitados)
        _aplicar_niveles(niveles, existentes, quitados)
        _aplicar_general(general, config)
        if reclasificar:
            reclasificar_alumnos(ahora=ahora)
            reconciliar_alertas(ahora=ahora)
    return serializar_config()
