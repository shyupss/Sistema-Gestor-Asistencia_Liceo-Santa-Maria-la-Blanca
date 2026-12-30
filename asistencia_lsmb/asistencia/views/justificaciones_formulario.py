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


def _leer_fecha(texto):
    """Devuelve (fecha, es_valida). Un texto vacío no es un error: devuelve (None, True)."""
    texto = (texto or '').strip()
    if not texto:
        return None, True
    try:
        fecha = parse_date(texto)
    except ValueError:  # formato correcto pero fecha imposible, p. ej. 2026-02-30
        fecha = None
    return fecha, fecha is not None


def pagina_justificaciones_formulario(request):
    alcance = alcance_o_denegar(request)
    fecha_hoy = timezone.localdate()
    # Base de la lista y del POST: solo se puede registrar para alumnos que ve la sesión.
    alumnos_visibles = alcance.filtrar_alumnos(Alumno.objects.all(), periodo_actual(fecha_hoy), fecha_hoy)
    tipo = request.GET.get('tipo')
    busqueda_estudiante = ''
    estudiante_id = ''
    estudiante_contexto = None
    # Lo que la plantilla muestra si el registro falla: errores por campo (clave = campo) y lo que la persona escribió.
    errores = {}
    errores_generales = []
    valores = {'fecha_inicio': '', 'fecha_fin': '', 'resumen': '', 'detalle': ''}
    adjuntos_perdidos = 0

    if tipo not in TIPOS_VALIDOS:
        raise Http404("Tipo de formulario no válido")

    volver_url = volver_seguro(request, request.GET.get('next'))
    volver_label = volver_url.strip("/").split("/")[-1].lower() or "inicio"

    if request.method == 'POST':
        tipo_enviado = request.POST.get('tipo')
        if tipo_enviado in TIPOS_VALIDOS:
            tipo = tipo_enviado
        else:
            errores_generales.append('El tipo de registro no es válido.')
        volver_url = volver_seguro(request, request.POST.get('next'))
        busqueda = request.POST.get('busqueda_estudiante', '').strip()
        estudiante_id = request.POST.get('estudiante_id', '').strip()
        busqueda_estudiante = busqueda
        resumen = request.POST.get('resumen', '').strip()
        detalle = request.POST.get('detalle', '').strip()
        valores = {
            'fecha_inicio': request.POST.get('fecha_inicio', '').strip(),
            'fecha_fin': request.POST.get('fecha_fin', '').strip(),
            'resumen': resumen,
            'detalle': detalle,
        }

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
            errores['estudiante'] = 'Selecciona un estudiante válido de la lista.'
            estudiante_id = ''  # un id fuera de la lista (o inválido) no vuelve al formulario
        else:
            estudiante_id = str(estudiante.pk)  # si se encontró por texto, el formulario vuelve con la selección hecha
            matriculas = estudiante.matriculas_formulario
            estudiante_contexto = {
                'alumno': estudiante,
                'curso': matriculas[0].curso if matriculas else None,
                'apoderado': estudiante.apoderados.first(),
            }

        if tipo == 'retiro':
            # Un retiro es solo del día de hoy. Los campos de fecha vienen bloqueados (y el navegador no envía los
            # bloqueados), así que la fecha la fija el servidor y no se confía en nada de lo que llegue.
            fecha_inicio = fecha_fin = fecha_hoy
        else:
            fecha_inicio, inicio_valido = _leer_fecha(request.POST.get('fecha_inicio'))
            fecha_fin, fin_valido = _leer_fecha(request.POST.get('fecha_fin'))
            if not inicio_valido:
                errores['fecha_inicio'] = 'La fecha «Desde» no es válida.'
            elif fecha_inicio is None:
                errores['fecha_inicio'] = 'Indica la fecha «Desde».'
            if not fin_valido:
                errores['fecha_fin'] = 'La fecha «Hasta» no es válida.'
            elif 'fecha_inicio' not in errores:
                if fecha_fin is None:
                    fecha_fin = fecha_inicio  # «Hasta» vacío: solo se justifica el día «Desde»
                elif fecha_fin < fecha_inicio:
                    errores['fecha_fin'] = 'La fecha «Hasta» no puede ser anterior a «Desde».'

        largo_maximo = Justificaciones._meta.get_field('resumen').max_length
        if not resumen:
            errores['resumen'] = 'Escribe un resumen breve.'
        elif len(resumen) > largo_maximo:
            errores['resumen'] = f'El resumen no puede superar los {largo_maximo} caracteres.'

        estado = (
            Estados_Solicitud.objects.filter(nombre__iexact=ESTADO_PENDIENTE)
            .order_by('id')
            .first()
        )
        if estado is None:
            errores_generales.append(f'No existe el estado inicial "{ESTADO_PENDIENTE}".')

        if not errores and not errores_generales:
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
            # Aviso verde (toast) en la página a la que se vuelve.
            sustantivo, participio = (
                ('Justificación', 'registrada') if tipo == 'justificacion' else ('Retiro', 'registrado')
            )
            messages.success(
                request,
                f'{sustantivo} para el estudiante {estudiante.nombre} {participio} correctamente.',
                extra_tags='toast',
            )
            return redirect(volver_url)

        # Los errores se muestran en el propio formulario (no como messages: así no quedan en cola para otra página).
        # El navegador no puede volver a poner los archivos en el campo, la plantilla avisa que hay que adjuntarlos otra vez.
        adjuntos_perdidos = len(request.FILES.getlist('adjuntos'))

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
        'errores': errores,
        'errores_generales': errores_generales,
        'valores': valores,
        'fecha_hoy': fecha_hoy,
        # Estado inicial del formulario para Alpine (la plantilla lo entrega con json_script).
        'datos_formulario': {
            'tipo': tipo,
            'desde': valores['fecha_inicio'],
            'hasta': valores['fecha_fin'],
            'hoy': fecha_hoy.isoformat(),
            'hoy_fmt': fecha_hoy.strftime('%d/%m/%Y'),
            'errores': errores,
            'generales': errores_generales,
            'adjuntos_perdidos': adjuntos_perdidos,
        },
    }
    return render(request, 'justificaciones/formulario.html', contexto)