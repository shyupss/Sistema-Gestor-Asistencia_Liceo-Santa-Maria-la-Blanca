"""Carga inicial de accesos: un Funcionario con su Cuenta por cada persona de la planilla del personal.

El correo de la planilla es el que debe usar la persona para entrar con Google: una Cuenta activa con ese correo es
lo que el sistema exige en el login. De la planilla salen RUT, nombre, correo y función; el rol sale de la función
(`clasificar`) y es lo único que no está en ella. Los permisos nunca los define la persona.

- Idempotente: lo que ya existe (por RUT o por correo) no se modifica; a un funcionario sin cuenta se le crea.
- La cuenta recibe el rol por defecto de su cargo; si el cargo no tiene, el que sale de la función de la planilla. Un
  cargo nuevo queda con ese rol como rol por defecto; uno que ya existe no se toca.
- Todo o nada: con `aplicar=True`, si alguna fila tiene problemas no se guarda nada.
- Sin `aplicar` solo informa: hace todo el trabajo dentro de una transacción y la deshace.
"""
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

import openpyxl
from django.db import transaction

from academico.models import normalizar_rut
from alertas.models import Cargo, Cuenta, Estado, EstadoNotificaRol, Funcionario, Permiso, Rol, RolPermiso

from .ambiente_prueba import NOTIFICA_MAS_GRAVE, NOTIFICA_NO_IDEALES


class AccesosError(Exception):
    """La planilla o la base no permiten ni empezar (columnas que faltan, permisos sin migrar)."""


@dataclass(frozen=True)
class RolAcceso:
    nombre: str
    alcance: str
    permisos: tuple
    notifica: str | None = None
    recibe_todos: bool = False


# Roles que crea la carga si no existen (un rol que ya existe no se toca). Solo permisos con efecto en el código.
ROLES = {
    rol.nombre: rol
    for rol in (
        RolAcceso("Rector", Rol.ALCANCE_TODOS, ("revisar_alertas", "configurar_umbrales"), NOTIFICA_MAS_GRAVE),
        RolAcceso("Inspector general", Rol.ALCANCE_TODOS, ("revisar_alertas", "cargar_datos"), NOTIFICA_MAS_GRAVE),
        RolAcceso("Inspector", Rol.ALCANCE_TODOS, ("revisar_alertas",), NOTIFICA_NO_IDEALES),
        RolAcceso("Trabajadora social", Rol.ALCANCE_TODOS, ("revisar_alertas",), recibe_todos=True),
        RolAcceso("Administrador", Rol.ALCANCE_TODOS, ("configurar_umbrales", "cargar_datos")),
        # Seleccionados: ve (y recibe correos de) los cursos donde es profesor jefe y los que se le asignen; sin
        # ninguno, no ve nada. Lo que lo hace "jefe" es quedar como Curso.profesor_jefe, no el rol.
        RolAcceso("Profesor", Rol.ALCANCE_SELECCIONADOS, ("revisar_alertas",), NOTIFICA_NO_IDEALES),
        RolAcceso("Funcionario", Rol.ALCANCE_SELECCIONADOS, ()),
    )
}
ROL_BASICO = "Funcionario"
CARGO_SIN_FUNCION = "Sin función"
# Cargos nuevos que el formulario de curso ofrece como profesor jefe (`Cargo.puede_ser_profesor_jefe`).
CARGOS_PROFESOR_JEFE = frozenset({"Profesor"})

COLUMNAS = {
    "run": {"doc run", "run", "rut"},
    "dv": {"doc dv", "dv", "digito verificador"},
    "nombre": {"doc nombre", "nombre", "nombres"},
    "paterno": {"doc paterno", "paterno", "apellido paterno"},
    "materno": {"doc materno", "materno", "apellido materno"},
    "funcion": {"funcion", "cargo"},
    "correo": {"correo", "email", "e mail", "correo electronico"},
}
OBLIGATORIAS = ("run", "dv", "nombre", "paterno", "funcion", "correo")
PARTICULAS = {"de", "del", "la", "las", "los", "y"}


def _clave(texto):
    """Minúsculas, sin tildes y con espacios simples: para comparar textos escritos a mano."""
    sin_tildes = unicodedata.normalize("NFD", str(texto or "")).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", sin_tildes.lower()).split())


def clasificar(funcion):
    """(cargo, rol) para el texto de la columna Función."""
    clave = _clave(funcion)
    if not clave:
        return CARGO_SIN_FUNCION, ROL_BASICO
    if clave in ("asistente social", "trabajadora social", "trabajador social"):
        return "Trabajadora social", "Trabajadora social"
    if clave in ("director", "directora"):
        return "Director", "Rector"
    if clave == "inspectora general" or clave == "inspector general":
        return "Inspector general", "Inspector general"
    if clave in ("inspector", "inspectora"):
        return "Inspector", "Inspector"
    if clave in ("informatico", "informatica"):
        return "Informático", "Administrador"
    if clave.split()[0] in ("docente", "docentes", "profesor", "profesora"):
        # El formulario de curso ofrece como profesor jefe a quien tiene el cargo "Profesor".
        return "Profesor", "Profesor"
    texto = " ".join(str(funcion).split())
    return texto[:1].upper() + texto[1:], ROL_BASICO


def _nombre_propio(texto):
    """Cada palabra con mayúscula inicial, salvo las partículas (de, del, la...) que no abren el texto."""
    palabras = []
    for palabra in str(texto or "").split():
        palabra = palabra.lower()
        palabras.append(palabra if palabra in PARTICULAS and palabras else palabra[:1].upper() + palabra[1:])
    return " ".join(palabras)


def nombre_completo(nombre, paterno, materno):
    partes = (str(parte or "").strip() for parte in (nombre, paterno, materno))
    return _nombre_propio(" ".join(parte for parte in partes if parte))[:100]


def _digito_verificador(run):
    suma, factor = 0, 2
    for digito in reversed(str(run)):
        suma += int(digito) * factor
        factor = 2 if factor == 7 else factor + 1
    resto = 11 - suma % 11
    return "K" if resto == 10 else "0" if resto == 11 else str(resto)


@dataclass(frozen=True)
class FilaPersonal:
    numero: int
    run: object
    dv: object
    nombre: object
    paterno: object
    materno: object
    funcion: object
    correo: object


def leer_planilla(ruta):
    """Filas de la primera hoja de la planilla. Las columnas se reconocen por su título, en cualquier orden."""
    try:
        libro = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    except Exception as exc:  # archivo inexistente, corrupto o de otro formato
        raise AccesosError(f"No se pudo abrir la planilla: {exc}") from exc
    try:
        hoja = libro.worksheets[0]
        filas = hoja.iter_rows(values_only=True)
        encabezado = next(filas, None)
        if encabezado is None:
            raise AccesosError("La planilla está vacía.")
        indices = {}
        for posicion, titulo in enumerate(encabezado):
            for campo, sinonimos in COLUMNAS.items():
                if campo not in indices and _clave(titulo) in sinonimos:
                    indices[campo] = posicion
        faltan = [campo for campo in OBLIGATORIAS if campo not in indices]
        if faltan:
            encontrados = ", ".join(str(t).strip() for t in encabezado if t not in (None, "")) or "ninguna"
            raise AccesosError(f"Faltan las columnas {', '.join(faltan)}. Columnas encontradas: {encontrados}.")
        resultado = []
        for numero, fila in enumerate(filas, start=2):
            if not any(celda not in (None, "") for celda in fila):
                continue
            valores = {
                campo: (fila[indices[campo]] if campo in indices and indices[campo] < len(fila) else None)
                for campo in COLUMNAS
            }
            resultado.append(FilaPersonal(numero=numero, **valores))
        return resultado
    finally:
        libro.close()


@dataclass
class Resultado:
    leidas: int = 0
    funcionarios_nuevos: int = 0
    cuentas_nuevas: int = 0
    ya_existian: int = 0
    cargos_nuevos: list = field(default_factory=list)
    roles_nuevos: list = field(default_factory=list)
    cuentas_por_rol: Counter = field(default_factory=Counter)
    mapeo: Counter = field(default_factory=Counter)  # (función escrita, cargo, rol) -> personas
    problemas: list = field(default_factory=list)  # (fila, motivo): sin datos personales
    avisos: list = field(default_factory=list)
    aplicado: bool = False


def _preparar_fila(fila):
    """(rut, correo, nombre, funcion) normalizados, o un motivo de rechazo (str)."""
    run = str(fila.run).strip().replace(".", "") if fila.run is not None else ""
    if run.endswith(".0"):
        run = run[:-2]
    dv = str(fila.dv).strip().upper() if fila.dv is not None else ""
    if not run.isdigit() or not dv:
        return "RUN o dígito verificador vacío o inválido"
    if _digito_verificador(run) != dv:
        return "el dígito verificador no corresponde al RUN"
    correo = str(fila.correo or "").strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", correo) or len(correo) > 100:
        return "correo vacío o inválido"
    nombre = nombre_completo(fila.nombre, fila.paterno, fila.materno)
    if not _nombre_propio(fila.nombre) or not _nombre_propio(fila.paterno):
        return "falta el nombre o el apellido paterno"
    return normalizar_rut(f"{run}{dv}"), correo, nombre, str(fila.funcion or "").strip()


@transaction.atomic
def crear_accesos(filas, *, aplicar=False):
    """Crea cargos, roles, funcionarios y cuentas. Sin `aplicar` no guarda nada; con él, solo si no hay problemas."""
    resultado = Resultado(leidas=len(filas))
    permisos = {p.codigo: p for p in Permiso.objects.all()}
    necesarios = {codigo for rol in ROLES.values() for codigo in rol.permisos}
    if necesarios - set(permisos):
        raise AccesosError(
            f"Faltan los permisos {', '.join(sorted(necesarios - set(permisos)))}: ejecuta primero las migraciones."
        )
    no_ideales = list(Estado.objects.filter(es_no_ideal=True).order_by("umbral_minimo", "pk"))
    estados_que_notifican = {None: [], NOTIFICA_MAS_GRAVE: no_ideales[:1], NOTIFICA_NO_IDEALES: no_ideales}
    if not no_ideales:
        resultado.avisos.append(
            "No hay estados de alerta no ideales (ejecuta sembrar_estados): los roles nuevos quedan sin estados "
            "que los notifiquen."
        )

    cargos, roles = {}, {}

    def cargo_de(nombre, nombre_rol):
        if nombre not in cargos:
            cargo = Cargo.objects.filter(nombre__iexact=nombre).first()
            if cargo is None:
                cargo = Cargo.objects.create(
                    nombre=nombre, rol_por_defecto=rol_de(nombre_rol),
                    puede_ser_profesor_jefe=nombre in CARGOS_PROFESOR_JEFE,
                )
                resultado.cargos_nuevos.append(nombre)
            cargos[nombre] = cargo
        return cargos[nombre]

    def rol_de(nombre):
        if nombre not in roles:
            datos = ROLES[nombre]
            rol = Rol.objects.filter(nombre__iexact=datos.nombre).first()
            if rol is None:
                rol = Rol.objects.create(
                    nombre=datos.nombre, alcance=datos.alcance, recibe_todos_los_cursos_marcados=datos.recibe_todos,
                )
                resultado.roles_nuevos.append(nombre)
                for codigo in datos.permisos:
                    RolPermiso.objects.create(rol=rol, permiso=permisos[codigo])
                for estado in estados_que_notifican[datos.notifica]:
                    EstadoNotificaRol.objects.create(estado=estado, rol=rol)
            roles[nombre] = rol
        return roles[nombre]

    vistos_rut, vistos_correo = {}, {}
    for fila in filas:
        preparada = _preparar_fila(fila)
        if isinstance(preparada, str):
            resultado.problemas.append((fila.numero, preparada))
            continue
        rut, correo, nombre, funcion = preparada
        if rut in vistos_rut or correo in vistos_correo:
            anterior = vistos_rut.get(rut) or vistos_correo.get(correo)
            resultado.problemas.append((fila.numero, f"RUT o correo repetido en la planilla (ya en la fila {anterior})"))
            continue
        vistos_rut[rut] = vistos_correo[correo] = fila.numero

        por_rut = Funcionario.objects.filter(rut=rut).first()
        por_correo = Funcionario.objects.filter(email__iexact=correo).first()
        if por_rut and por_correo and por_rut.pk != por_correo.pk:
            resultado.problemas.append((fila.numero, "el RUT y el correo ya pertenecen a funcionarios distintos"))
            continue
        existente = por_rut or por_correo
        if existente and (existente.rut != rut or existente.email.lower() != correo):
            resultado.problemas.append((
                fila.numero, "el RUT o el correo ya existe en el sistema con otros datos (no se modifica)",
            ))
            continue

        nombre_cargo, nombre_rol = clasificar(funcion)
        resultado.mapeo[(funcion or "(vacía)", nombre_cargo, nombre_rol)] += 1
        if existente is None:
            funcionario = Funcionario.objects.create(
                cargo=cargo_de(nombre_cargo, nombre_rol), rut=rut, nombre=nombre, email=correo,
            )
            resultado.funcionarios_nuevos += 1
        else:
            funcionario = existente
        if Cuenta.objects.filter(funcionario=funcionario).exists():
            resultado.ya_existian += 1
            continue
        rol = funcionario.cargo.rol_por_defecto or rol_de(nombre_rol)
        Cuenta.objects.create(funcionario=funcionario, rol=rol)
        resultado.cuentas_nuevas += 1
        resultado.cuentas_por_rol[rol.nombre] += 1

    if aplicar and not resultado.problemas:
        resultado.aplicado = True
    else:
        transaction.set_rollback(True)
    return resultado
