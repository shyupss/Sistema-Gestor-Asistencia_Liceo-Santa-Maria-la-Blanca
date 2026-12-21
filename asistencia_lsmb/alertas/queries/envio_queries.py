"""Consultas del envío programado: el registro de cada envío y quién ya fue notificado."""
from django.db import transaction
from django.db.models import F

from alertas.models import EnvioProgramado, Notificacion


def obtener_o_crear_envio(fecha_programada, ahora):
    """(EnvioProgramado, creado) del momento programado; lo crea con `inicio` = ahora si falta.

    `fecha_programada` es única: de dos llamadas simultáneas, solo una lo crea.
    """
    with transaction.atomic():
        return EnvioProgramado.objects.get_or_create(
            fecha_programada=fecha_programada, defaults={"inicio": ahora},
        )


def reclamar_reintento(envio, ahora):
    """Toma un envío sin terminar para un nuevo intento; False si otro lo tomó antes.

    Es un UPDATE condicionado al `inicio` que se leyó: solo uno de dos intentos
    simultáneos lo logra.
    """
    filas = EnvioProgramado.objects.filter(
        pk=envio.pk, fin__isnull=True, inicio=envio.inicio,
    ).update(inicio=ahora, intentos=F("intentos") + 1)
    return filas == 1


def bloquear_envio(envio_pk):
    """Bloquea la fila del envío hasta el final de la transacción (serializa a quienes lo procesan)."""
    return EnvioProgramado.objects.select_for_update().get(pk=envio_pk)


def registrar_resultado(envio_pk, enviados, fallidos, fin):
    """Suma `enviados`, fija `fallidos` y marca `fin` (None deja el envío abierto para reintentar)."""
    EnvioProgramado.objects.filter(pk=envio_pk).update(
        enviados=F("enviados") + enviados, fallidos=fallidos, fin=fin,
    )


def cerrar_envio(envio_pk, fin):
    EnvioProgramado.objects.filter(pk=envio_pk).update(fin=fin)


def fue_notificado_desde(funcionario_id, desde, canal):
    """Si el funcionario tiene una Notificacion por `canal` de `desde` en adelante."""
    return Notificacion.objects.filter(
        funcionario_id=funcionario_id, canal=canal, fecha_envio__gte=desde,
    ).exists()
