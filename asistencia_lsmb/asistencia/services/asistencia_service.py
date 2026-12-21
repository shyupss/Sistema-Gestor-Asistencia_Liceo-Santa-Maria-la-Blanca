from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Count, Q

from alertas.models import Estado
from alertas.models import EstadoAlumno, HistorialEstadoAlumno
from alertas.services.alertas_service import sincronizar_alerta
from alertas.services.niveles import clasificar_asistencia  # noqa: F401 (se sigue importando desde aquí)
from asistencia.models import Asistencia_Alumnos, Justificaciones


def preparar_cursos(cursos):
    estados = list(Estado.objects.order_by("-umbral_minimo"))

    for curso in cursos:
        curso.asistencia = (
            round(
                (curso.total_registros - curso.total_ausencias)
                * 100
                / curso.total_registros
            )
            if curso.total_registros
            else 0
        )

        estado = clasificar_asistencia(curso.asistencia, estados)

        if estado and curso.total_registros:
            curso.estado_asistencia = estado.nombre
            curso.genera_alerta = estado.es_no_ideal
        else:
            curso.estado_asistencia = "Sin datos"
            curso.genera_alerta = False

        curso.pendiente = not curso.registrada_hoy

    return cursos, {
        "alertas": contar_alertas(cursos),
    }


def contar_alertas(cursos):
    conteo = {}

    for curso in cursos:
        estado = curso.estado_asistencia
        conteo[estado] = conteo.get(estado, 0) + 1

    return conteo


def obtener_justificacion_aplicable(alumno, fecha):
    return (
        Justificaciones.objects.filter(
            alumno=alumno,
            # Solo se aplican justificaciones que cubren la fecha de asistencia.
            estado_solicitud__cubre_ausencia=True,
            fecha_inicio__lte=fecha,
            fecha_fin__gte=fecha,
        )
        .select_related("estado_solicitud")
        .order_by("-fecha_resolucion", "-pk")
        .first()
    )


def recalcular_estado_alumno(alumno, periodo, sincronizar_alertas=True):
    # Una ausencia justificada no reduce el porcentaje de asistencia.
    resumen = Asistencia_Alumnos.objects.filter(
        alumno=alumno,
        paso_lista__curso__periodo=periodo,
    ).aggregate(
        total=Count("id"),
        ausencias=Count(
            "id",
            filter=(
                Q(tipo_asistencia__cuenta_como_ausencia=True)
                & (
                    Q(justificacion__isnull=True)
                    | Q(justificacion__estado_solicitud__cubre_ausencia=False)
                )
            ),
        ),
    )

    total = resumen["total"] or 0
    ausencias = resumen["ausencias"] or 0
    porcentaje = (
        (Decimal(total - ausencias) * Decimal("100") / Decimal(total))
        .quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if total
        else Decimal("0.00")
    )

    estado = clasificar_asistencia(
        porcentaje,
        list(Estado.objects.order_by("-umbral_minimo")),
    )
    if estado is None:
        return None

    # Registra el estado inicial y cada cambio, sin duplicar entradas si se mantiene.
    estado_anterior = EstadoAlumno.objects.filter(
        alumno=alumno,
        periodo=periodo,
    ).first()
    estado_alumno, creado = EstadoAlumno.objects.update_or_create(
        alumno=alumno,
        periodo=periodo,
        defaults={
            "estado": estado,
            "porcentaje_asistencia": porcentaje,
        },
    )

    if creado or estado_anterior.estado_id != estado.id:
        HistorialEstadoAlumno.objects.create(
            alumno=alumno,
            periodo=periodo,
            estado_nuevo=estado,
            estado_anterior=estado_anterior.estado if estado_anterior else None,
        )

    if sincronizar_alertas:
        sincronizar_alerta(alumno, periodo, estado)

    return estado_alumno