from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from babel.dates import format_datetime, format_date

from alertas.queries.periodo_queries import periodo_actual
from alertas.services.alcance_sesion import alcance_o_denegar
from asistencia.models import Estados_Solicitud, Justificaciones
from asistencia.models import Asistencia_Alumnos
from asistencia.constantes import ESTADO_ACEPTADA, ESTADO_RECHAZADA
from asistencia.services.asistencia_service import recalcular_estado_alumno
from academico.models import PeriodoAcademico
from asistencia.views.navegacion import volver_seguro

# Texto del aviso según el tipo
RESULTADO_AVISO = {
    ESTADO_ACEPTADA: {'justificacion': 'aceptada', 'retiro': 'aceptado'},
    ESTADO_RECHAZADA: {'justificacion': 'rechazada', 'retiro': 'rechazado'},
}

def pagina_justificaciones_ficha(request):
    alcance = alcance_o_denegar(request)
    id_justificacion = request.GET.get('id')
    justificacion = get_object_or_404(
        Justificaciones.objects.select_related(
            'alumno', 'estado_solicitud', 'funcionario_resuelve'
        ).prefetch_related('adjuntos'),
        pk=id_justificacion,
    )
    # Antes de leer o resolver: fuera del alcance responde 404, también por POST.
    fecha_hoy = timezone.localdate()
    alcance.exigir_alumno(justificacion.alumno, periodo_actual(fecha_hoy), fecha_hoy)

    if request.method == 'POST':
        accion = request.POST.get('accion')
        nombre_estado = {
            'aceptar': ESTADO_ACEPTADA,
            'rechazar': ESTADO_RECHAZADA,
        }.get(accion)

        if nombre_estado and not justificacion.estado_solicitud.es_estado_final:
            estado = get_object_or_404(Estados_Solicitud, nombre__iexact=nombre_estado)
            with transaction.atomic():
                justificacion.estado_solicitud = estado
                justificacion.fecha_resolucion = timezone.now()
                justificacion.funcionario_resuelve = alcance.funcionario
                justificacion.save(update_fields=['estado_solicitud', 'fecha_resolucion', 'funcionario_resuelve'])

                if estado.cubre_ausencia:
                    # Vincula las ausencias del rango y recalcula cada periodo afectado.
                    asistencias = Asistencia_Alumnos.objects.filter(
                        alumno=justificacion.alumno,
                        paso_lista__fecha__gte=justificacion.fecha_inicio,
                        paso_lista__fecha__lte=justificacion.fecha_fin,
                        tipo_asistencia__cuenta_como_ausencia=True,
                    )
                    asistencias.update(justificacion=justificacion)
                    periodos = PeriodoAcademico.objects.filter(
                        id__in=asistencias.values("paso_lista__curso__periodo_id")
                    )
                    for periodo in periodos:
                        recalcular_estado_alumno(justificacion.alumno, periodo)
            sustantivo = 'Justificación' if justificacion.tipo == 'justificacion' else 'Retiro'
            resultado = RESULTADO_AVISO[nombre_estado][justificacion.tipo]
            messages.success(
                request,
                f'{sustantivo} del estudiante {justificacion.alumno.nombre} {resultado}.',
                extra_tags='toast',
            )
        else:
            messages.error(request, 'La acción solicitada no es válida.', extra_tags='toast')

        volver_url = volver_seguro(request, request.POST.get('next'))
        return redirect(volver_url)

    matricula = justificacion.alumno.matriculas.select_related('curso').order_by('-fecha_matricula').first()

    bitacora = [
        {
            'tipo': 'creacion',
            'fecha': justificacion.fecha_registro,
        },
    ]
    if justificacion.fecha_resolucion:
        bitacora.append({
            'tipo': 'revision',
            'autor': justificacion.funcionario_resuelve.nombre if justificacion.funcionario_resuelve else None,
            'fecha': justificacion.fecha_resolucion,
        })
    bitacora.append({
        'tipo': 'actual',
        'estado': justificacion.estado_solicitud.nombre,
    })

    volver_url = volver_seguro(request, request.GET.get('next'))
    volver_label = volver_url.strip("/").split("/")[-1].lower() or "inicio" 

    contexto = {
        'page_title': 'Justificación' if justificacion.tipo == 'justificacion' else 'Retiro',
        'volver_url': volver_url,
        'volver_label': volver_label,

        'nombre': justificacion.alumno.nombre,
        'alumno_id': justificacion.alumno_id,
        'rut': justificacion.alumno.rut,
        'curso': matricula.curso if matricula else None,
        'estado': justificacion.estado_solicitud.nombre,
        'tipo': justificacion.tipo,
        'pendiente': not justificacion.estado_solicitud.es_estado_final,
        'periodo': '{} al {}'.format(
            format_date(justificacion.fecha_inicio, 'd MMMM yyyy', locale='es_CL'),
            format_date(justificacion.fecha_fin, 'd MMMM yyyy', locale='es_CL'),
        ),
        'registro': format_datetime(timezone.localtime(justificacion.fecha_registro), 'd/MM/yyyy, HH:mm', locale='es_CL'),
        'resumen': justificacion.resumen,
        'detalle': justificacion.motivo,
        'documentos': [
            {'nombre': adjunto.nombre_original, 'url': adjunto.archivo.url}
            for adjunto in justificacion.adjuntos.all()
        ],
        'bitacora': bitacora,
    }
    return render(request, 'justificaciones/ficha.html', contexto)