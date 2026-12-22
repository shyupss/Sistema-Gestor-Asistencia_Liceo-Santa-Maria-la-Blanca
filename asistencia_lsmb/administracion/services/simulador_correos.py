"""Simulador de correos de alertas (Administración → Simulador de correos).

Sirve para mostrar en vivo qué correo le llegaría a cada destinatario y para enviarlo de prueba a una dirección
escrita en pantalla. Un correo de prueba nunca sale a la dirección del funcionario, lleva en el asunto
«[PRUEBA para <correo real>]» y no registra ninguna Notificacion: no afecta a los envíos reales ni a su control
de envíos repetidos.

Los destinatarios son los mismos de los envíos reales (funcionarios activos, con cuenta activa, cuyo rol tiene
«Revisar alertas»); lo que cada uno recibe es lo que calcula `construir_resumen`.
"""
import dataclasses
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils import timezone

from alertas.models import Funcionario
from alertas.queries.destinatario_queries import funcionarios_con_permiso, nombre_del_rol
from alertas.queries.periodo_queries import periodo_actual
from alertas.services.alertas_service import PERMISO_REVISAR_ALERTAS
from alertas.services.envio_alertas import (
    SIN_CONTENIDO,
    asunto_de_prueba,
    destino_prueba,
    enviar_resumen,
    enviar_resumenes,
    renderizar_correo,
)
from alertas.services.resumen_alertas import construir_resumen, construir_resumenes

LARGO_MAXIMO_DESTINO = 254


@dataclass(frozen=True)
class FilaSimulador:
    """Un destinatario del simulador: su funcionario, su rol y su resumen (None si hoy no tiene alertas)."""

    funcionario: Funcionario
    rol: str
    resumen: object

    @property
    def con_contenido(self):
        return self.resumen is not None

    @property
    def total_cursos(self):
        return self.resumen.total_cursos if self.resumen else 0

    @property
    def total_alumnos(self):
        return self.resumen.total_alumnos if self.resumen else 0

    @property
    def tiene_correo(self):
        return bool((self.funcionario.email or "").strip())


def hay_periodo_vigente(hoy=None):
    return periodo_actual(hoy or timezone.localdate()) is not None


def filas_destinatarios(hoy=None):
    """Todos los destinatarios posibles: primero los que tienen contenido hoy, luego por nombre."""
    hoy = hoy or timezone.localdate()
    funcionarios = list(funcionarios_con_permiso(PERMISO_REVISAR_ALERTAS))
    resumenes = {resumen.funcionario.pk: resumen for resumen in construir_resumenes(funcionarios, hoy)}
    filas = [
        FilaSimulador(funcionario, nombre_del_rol(funcionario), resumenes.get(funcionario.pk))
        for funcionario in funcionarios
    ]
    return sorted(filas, key=lambda fila: (not fila.con_contenido, fila.funcionario.nombre.lower(), fila.funcionario.pk))


def fila_de(funcionario_id, hoy=None):
    """La fila de un destinatario, o None si ese funcionario no es destinatario de alertas."""
    funcionario = funcionarios_con_permiso(PERMISO_REVISAR_ALERTAS).filter(pk=funcionario_id).first()
    if funcionario is None:
        return None
    resumen = construir_resumen(funcionario, hoy=hoy or timezone.localdate())
    return FilaSimulador(funcionario, nombre_del_rol(funcionario), resumen)


def correo_de_prueba(fila):
    """El correo tal como saldría en una prueba (con el asunto de prueba). Pide una fila con contenido."""
    correo = renderizar_correo(fila.resumen)
    return dataclasses.replace(correo, asunto=asunto_de_prueba(correo.asunto, fila.funcionario.email))


def destino_sugerido(funcionario):
    """Dirección que aparece escrita de antemano: la de pruebas del servidor o, si no hay, la del propio usuario."""
    return destino_prueba() or ((getattr(funcionario, "email", "") or "").strip())


def validar_destino(texto):
    """La dirección limpia o ValidationError con el mensaje para mostrar."""
    destino = (texto or "").strip()
    if not destino:
        raise ValidationError("Escribe la dirección a la que se enviarán los correos de prueba.")
    try:
        if len(destino) > LARGO_MAXIMO_DESTINO:
            raise ValidationError("demasiado largo")
        validate_email(destino)
    except ValidationError:
        raise ValidationError("La dirección escrita no es un correo válido.") from None
    return destino


def enviar_prueba(fila, destino):
    """Envía el correo de prueba de una fila. Devuelve ENVIADO, FALLIDO o SIN_CONTENIDO."""
    if not fila.con_contenido:
        return SIN_CONTENIDO
    return enviar_resumen(fila.resumen, destino=destino)


def enviar_pruebas(destino, hoy=None):
    """Envía la prueba de cada destinatario con contenido, todas a `destino`. Devuelve un ResultadoEnvio."""
    return enviar_resumenes(hoy=hoy or timezone.localdate(), destino=destino)
