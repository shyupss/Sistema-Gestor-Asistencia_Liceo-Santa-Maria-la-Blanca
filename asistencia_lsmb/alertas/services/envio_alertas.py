"""Correo de alertas: arma el mensaje desde un ResumenDestinatario, lo envía y registra la Notificacion.

Aquí cada llamada envía: la programación y la protección contra envíos repetidos
están en envio_programado.py, que usa estas funciones y los registros de Notificacion.

Con NOTIFICACIONES_MODO_PRUEBA el correo lleva al inicio un aviso con el funcionario
al que le correspondería y su asunto lleva el rol. Con NOTIFICACIONES_DESTINO_PRUEBA todos
los correos salen a esa dirección en vez de a la del funcionario (e implica el modo de
prueba). En ambos casos el registro de la Notificacion no cambia.
"""
import logging
from dataclasses import dataclass

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from alertas.models import Funcionario, Notificacion, NotificacionCurso
from alertas.queries.destinatario_queries import funcionarios_con_permiso, nombre_del_rol
from alertas.services.alertas_service import PERMISO_REVISAR_ALERTAS
from alertas.services.colores_nivel import tonos_correo
from alertas.services.formato import formatear_nivel, formatear_porcentaje, formatear_revision
from alertas.services.resumen_alertas import construir_resumenes

logger = logging.getLogger(__name__)

ENVIADO = "enviado"
FALLIDO = "fallido"
SIN_CORREO = "sin_correo"
SIN_CONTENIDO = "sin_contenido"

SIN_ROL = "sin rol"

CANAL = "email"
# Pantalla donde se ven las alertas (alertas/urls.py). Si no existe, el link va a la raíz.
URL_ALERTAS = "alertas"
TEMPLATE_TEXTO = "alertas/correo/resumen.txt"
TEMPLATE_HTML = "alertas/correo/resumen.html"


@dataclass(frozen=True)
class CorreoRenderizado:
    asunto: str
    texto: str
    html: str


@dataclass(frozen=True)
class EnvioFuncionario:
    funcionario: Funcionario
    resultado: str  # ENVIADO, FALLIDO, SIN_CORREO o SIN_CONTENIDO


@dataclass(frozen=True)
class ResultadoEnvio:
    enviados: int
    fallidos: int
    sin_correo: int
    sin_contenido: int
    detalle: tuple[EnvioFuncionario, ...]


def _cantidad(numero, singular, plural):
    return f"{numero} {singular if numero == 1 else plural}"


def link_al_sistema():
    """SITE_BASE_URL (sin barra final) más la ruta de las alertas; "" si SITE_BASE_URL está vacío."""
    base = (getattr(settings, "SITE_BASE_URL", "") or "").strip().rstrip("/")
    if not base:
        return ""
    try:
        ruta = reverse(URL_ALERTAS)
    except NoReverseMatch:
        ruta = "/"
    return base + ruta


def destino_prueba():
    """NOTIFICACIONES_DESTINO_PRUEBA sin espacios; "" si no hay redirección de pruebas."""
    return (getattr(settings, "NOTIFICACIONES_DESTINO_PRUEBA", "") or "").strip()


def _aviso_prueba(funcionario):
    """Datos del aviso del modo de prueba (a quién le correspondería el correo); None si está apagado.

    Se enciende con NOTIFICACIONES_MODO_PRUEBA o con NOTIFICACIONES_DESTINO_PRUEBA.
    """
    if not (getattr(settings, "NOTIFICACIONES_MODO_PRUEBA", False) or destino_prueba()):
        return None
    return {
        "nombre": funcionario.nombre,
        "rol": " ".join(nombre_del_rol(funcionario).split()) or SIN_ROL,
        "correo": (funcionario.email or "").strip(),
    }


def _frase_total(resumen):
    """Cuántos alumnos con alerta vigente tiene el destinatario y cuántos faltan por revisar."""
    alumnos = _cantidad(resumen.total_alumnos, "alumno", "alumnos")
    cursos = _cantidad(resumen.total_cursos, "curso", "cursos")
    sin_revisar = resumen.total_sin_revisar
    revisadas = resumen.total_alumnos - sin_revisar
    if not revisadas:
        return f"Tienes {alumnos} con alertas sin revisar en {cursos}."
    if not sin_revisar:
        return f"Tienes {alumnos} con alertas vigentes en {cursos}; todas ya fueron revisadas."
    return (
        f"Tienes {alumnos} con alertas vigentes en {cursos}: {sin_revisar} sin revisar y "
        f"{_cantidad(revisadas, 'ya revisada', 'ya revisadas')}."
    )


def _contexto(resumen, asunto, aviso_prueba=None):
    return {
        "asunto": asunto,
        "nombre": resumen.funcionario.nombre,
        "frase_total": _frase_total(resumen),
        "cursos": [
            {
                "etiqueta": curso.nombre,
                "total": _cantidad(curso.total_alumnos, "alumno", "alumnos"),
                "alumnos": [
                    {
                        "nombre": alumno.nombre,
                        "estado": alumno.estado,
                        "nivel": formatear_nivel(alumno.nivel),
                        "porcentaje": formatear_porcentaje(alumno.porcentaje),
                        "fecha": alumno.fecha_alerta.strftime("%d/%m/%Y"),
                        "tonos": tonos_correo(alumno.color),
                        "revision": (
                            formatear_revision(alumno.revisada_por, alumno.fecha_revision)
                            if alumno.revisada else ""
                        ),
                    }
                    for alumno in curso.alumnos
                ],
                "restantes": curso.restantes,
            }
            for curso in resumen.cursos
        ],
        "link": link_al_sistema(),
        "aviso_prueba": aviso_prueba,
    }


def renderizar_correo(resumen):
    """Asunto, texto plano y HTML del correo de un ResumenDestinatario.

    El asunto no lleva nombres de alumnos. El HTML se renderiza con autoescape;
    el texto plano, sin escapar. En modo de prueba, el asunto lleva el rol del
    funcionario y el cuerpo un aviso al inicio.
    """
    asunto = (
        "Alertas de asistencia: "
        f"{_cantidad(resumen.total_alumnos, 'alumno', 'alumnos')} en "
        f"{_cantidad(resumen.total_cursos, 'curso', 'cursos')}"
    )
    aviso = _aviso_prueba(resumen.funcionario)
    if aviso:
        asunto = f"[PRUEBA: {aviso['rol']}] {asunto}"
    contexto = _contexto(resumen, asunto, aviso)
    return CorreoRenderizado(
        asunto=asunto,
        texto=render_to_string(TEMPLATE_TEXTO, contexto),
        html=render_to_string(TEMPLATE_HTML, contexto),
    )


def _registrar(resumen, ahora):
    with transaction.atomic():
        notificacion = Notificacion.objects.create(
            funcionario=resumen.funcionario, canal=CANAL, fecha_envio=ahora,
        )
        NotificacionCurso.objects.bulk_create([
            NotificacionCurso(notificacion=notificacion, curso=curso.curso)
            for curso in resumen.cursos
        ])


def asunto_de_prueba(asunto, correo_real):
    """Asunto de un correo de prueba: lleva a quién le correspondería ("sin correo" si no tiene)."""
    return f"[PRUEBA para {(correo_real or '').strip() or 'sin correo'}] {asunto}"


def enviar_resumen(resumen, ahora=None, destino=None):
    """Envía el correo del resumen y, si sale bien y no hay `destino`, registra la Notificacion.

    Con `destino`, el correo va a esa dirección con el prefijo "[PRUEBA para
    <correo real>]" y no se registra nada. Sin `destino`, NOTIFICACIONES_DESTINO_PRUEBA
    redirige el correo a esa dirección, pero se registra igual (es el envío normal).
    Devuelve ENVIADO, FALLIDO o SIN_CORREO.
    """
    funcionario = resumen.funcionario
    correo_real = (funcionario.email or "").strip()
    para = (destino or "").strip() or correo_real
    if not para:
        logger.warning("El funcionario %s no tiene correo: no se envía su resumen de alertas.", funcionario.pk)
        return SIN_CORREO

    if not (destino or "").strip():
        para = destino_prueba() or para  # redirección de pruebas

    correo = renderizar_correo(resumen)
    asunto = correo.asunto
    if destino:
        asunto = asunto_de_prueba(asunto, correo_real)
    mensaje = EmailMultiAlternatives(
        subject=asunto, body=correo.texto, from_email=settings.DEFAULT_FROM_EMAIL, to=[para],
    )
    mensaje.attach_alternative(correo.html, "text/html")
    try:
        mensaje.send(fail_silently=False)
    except Exception:
        logger.exception("Falló el envío del resumen de alertas al funcionario %s.", funcionario.pk)
        return FALLIDO

    if not destino:
        try:
            _registrar(resumen, ahora or timezone.now())
        except Exception:
            # El correo ya salió: no se reintenta.
            logger.exception(
                "El resumen de alertas se envió al funcionario %s, pero no se pudo registrar "
                "la notificación.", funcionario.pk,
            )
    return ENVIADO


def enviar_resumenes(funcionarios=None, hoy=None, ahora=None, destino=None):
    """Envía el resumen a cada destinatario con contenido y devuelve un ResultadoEnvio.

    `funcionarios` por defecto son los de funcionarios_con_permiso(PERMISO_REVISAR_ALERTAS);
    el detalle va ordenado por id. Un fallo con un destinatario no detiene a los demás.
    """
    hoy = hoy or timezone.localdate()
    if funcionarios is None:
        funcionarios = funcionarios_con_permiso(PERMISO_REVISAR_ALERTAS)
    funcionarios = sorted(funcionarios, key=lambda funcionario: funcionario.pk)
    resumenes = {resumen.funcionario.pk: resumen for resumen in construir_resumenes(funcionarios, hoy)}

    detalle = []
    for funcionario in funcionarios:
        resumen = resumenes.get(funcionario.pk)
        if resumen is None:
            resultado = SIN_CONTENIDO
        else:
            try:
                resultado = enviar_resumen(resumen, ahora, destino)
            except Exception:
                logger.exception("Falló el resumen de alertas del funcionario %s.", funcionario.pk)
                resultado = FALLIDO
        detalle.append(EnvioFuncionario(funcionario=funcionario, resultado=resultado))

    def contar(resultado):
        return sum(envio.resultado == resultado for envio in detalle)

    return ResultadoEnvio(
        enviados=contar(ENVIADO),
        fallidos=contar(FALLIDO),
        sin_correo=contar(SIN_CORREO),
        sin_contenido=contar(SIN_CONTENIDO),
        detalle=tuple(detalle),
    )
