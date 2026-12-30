from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect, render
from django.http import Http404
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.db.models import Prefetch, Q

from academico.models import Alumno, Matricula
from alertas.queries.periodo_queries import periodo_actual
from alertas.services.alcance_sesion import alcance_o_denegar
from asistencia.constantes import ESTADO_PENDIENTE
from asistencia.models import Adjunto_Justificacion, Estados_Solicitud, Justificaciones
from asistencia.views.navegacion import volver_seguro

TIPOS_VALIDOS = { 'justificacion', 'retiro' }

def pagina_justificaciones_formulario(request):
    alcance = alcance_o_denegar(request)
    fecha_hoy = timezone.localdate()
    # Base de la lista y del POST: solo se puede registrar para alumnos que ve la sesión.
    alumnos_visibles = alcance.filtrar_alumnos(Alumno.objects.all(), periodo_actual(fecha_hoy), fecha_hoy)
    tipo = request.GET.get('tipo')
    busqueda_estudiante = ''
    estudiante_id = ''
    estudiante_contexto = None

    if tipo not in TIPOS_VALIDOS:
        raise Http404("Tipo de formulario no válido")

    volver_url = volver_seguro(request, request.GET.get('next'))
    volver_label = volver_url.strip("/").split("/")[-1].lower() or "inicio" 

    if request.method == 'POST':
        tipo = request.POST.get('tipo')
        volver_url = volver_seguro(request, request.POST.get('next'))
        busqueda = request.POST.get('busqueda_estudiante', '').strip()
        estudiante_id = request.POST.get('estudiante_id', '').strip()
        busqueda_estudiante = busqueda
        fecha_inicio = parse_date(request.POST.get('fecha_inicio', ''))
        fecha_fin = parse_date(request.POST.get('fecha_fin', ''))
        resumen = request.POST.get('resumen', '').strip()
        detalle = request.POST.get('detalle', '').strip()

        errores = []
        estudiantes = alumnos_visibles.prefetch_related(
            Prefetch(
                'matriculas',
                queryset=Matricula.objects.select_related('curso').order_by('-fecha_matricula'),
                to_attr='matriculas_formulario',
            ),
            'apoderados',
        )
        estudiante = estudiantes.filter(pk=estudiante_id).first() if estudiante_id else None
        if estudiante is None:
            # Prioriza coincidencias exactas; si el nombre es parcial, solo autoselecciona si es único.
            estudiantes_exactos = estudiantes.filter(
                Q(rut__iexact=busqueda) | Q(nombre__iexact=busqueda)
            )
            if estudiantes_exactos.exists():
                estudiantes = estudiantes_exactos
            elif busqueda:
                estudiantes = estudiantes.filter(nombre__icontains=busqueda)
            else:
                estudiantes = estudiantes_exactos

        if estudiante is None and estudiantes.count() == 1:
            estudiante = estudiantes.first()

        if estudiante is None:
            errores.append('Selecciona un estudiante válido de la lista.')
        else:
            matriculas = estudiante.matriculas_formulario
            estudiante_contexto = {
                'alumno': estudiante,
                'curso': matriculas[0].curso if matriculas else None,
                'apoderado': estudiante.apoderados.first(),
            }
        if not fecha_inicio or not fecha_fin or fecha_fin < fecha_inicio:
            errores.append('El periodo indicado no es válido.')
        if not resumen:
            errores.append('El resumen es obligatorio.')
        if tipo not in TIPOS_VALIDOS:
            errores.append('El tipo de registro no es válido.')

        estado = (
            Estados_Solicitud.objects.filter(nombre__iexact=ESTADO_PENDIENTE)
            .order_by('id')
            .first()
        )
        if estado is None:
            errores.append(f'No existe el estado inicial "{ESTADO_PENDIENTE}".')

        if not errores:
            # La solicitud y sus adjuntos se crean juntos para evitar registros incompletos.
            with transaction.atomic():
                justificacion = Justificaciones.objects.create(
                    alumno=estudiante,
                    tipo=tipo,
                    estado_solicitud=estado,
                    fecha_inicio=fecha_inicio,
                    fecha_fin=fecha_fin,
                    resumen=resumen,
                    motivo=detalle,
                )
                for archivo in request.FILES.getlist('adjuntos'):
                    Adjunto_Justificacion.objects.create(
                        justificacion=justificacion,
                        archivo=archivo,
                        nombre_original=archivo.name,
                    )
            # DEFINITIVO: aviso verde (toast) en la página a la que se vuelve.
            sustantivo, participio = (
                ('Justificación', 'registrada') if tipo == 'justificacion' else ('Retiro', 'registrado')
            )
            messages.success(
                request,
                f'{sustantivo} para el estudiante {estudiante.nombre} {participio} correctamente.',
                extra_tags='toast',
            )
            return redirect(volver_url)

        # TEMPORAL (Fase 2 lo reemplaza): errores como avisos rojos mientras no existan los errores por campo.
        for error in errores:
            messages.error(request, error, extra_tags='toast')

    estudiantes_disponibles = alumnos_visibles.prefetch_related(
        Prefetch(
            'matriculas',
            queryset=Matricula.objects.select_related('curso').order_by('-fecha_matricula'),
            to_attr='matriculas_formulario',
        ),
        'apoderados',
    ).order_by('nombre')

    contexto = {
        'page_title': 'Nueva justificación' if tipo == 'justificacion' else 'Nuevo retiro' if tipo == 'retiro' else 'Nuevo registro',
        'tipo': tipo,
        'volver_url': volver_url,
        'volver_label': volver_label,
        'busqueda_estudiante': busqueda_estudiante,
        'estudiante_id': estudiante_id,
        'estudiantes_disponibles': estudiantes_disponibles,
        'estudiante_contexto': estudiante_contexto,
    }
    return render(request, 'justificaciones/formulario.html', contexto)