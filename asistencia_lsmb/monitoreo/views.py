from django.shortcuts import render
from django.utils import timezone
from alertas.models import Estado
from alertas.services.alcance_sesion import alcance_o_denegar
from monitoreo.queries.filtro_queries import obtener_periodo_activo
from monitoreo.services.filtro_service import (
    calcular_actividad_reciente,
    calcular_alertas_por_nivel,
    calcular_asistencia_general,
    calcular_evolucion_asistencia,
    calcular_justificaciones,
    calcular_tendencia_alertas,
    obtener_opciones_filtros,
    resolver_filtros_actividad_reciente,
    resolver_filtros_alertas_nivel,
    resolver_filtros_asistencia_general,
    resolver_filtros_evolucion,
    resolver_filtros_justificaciones,
    resolver_filtros_tendencia_alertas,
)
from monitoreo.services.monitoreo_service import preparar_dashboard


def pagina_monitoreo(request):
    alcance = alcance_o_denegar(request)
    fecha_hoy = timezone.localdate()
    periodo = obtener_periodo_activo(fecha_hoy)
    # Todo el panel se calcula solo sobre los cursos que ve la sesión (None = todos).
    curso_ids = alcance.curso_ids(periodo)

    # 1. Resolver filtros independientes para cada componente
    filtros_ag = resolver_filtros_asistencia_general(request.GET)
    filtros_evo = resolver_filtros_evolucion(request.GET)
    filtros_apn = resolver_filtros_alertas_nivel(request.GET)
    filtros_ten = resolver_filtros_tendencia_alertas(request.GET)
    filtros_just = resolver_filtros_justificaciones(request.GET)
    filtros_act = resolver_filtros_actividad_reciente(request.GET)

    # 2. Calcular datos aplicando los filtros correspondientes
    asistencia_general = calcular_asistencia_general(periodo, fecha_hoy, filtros_ag, curso_ids)
    evolucion_asistencia = calcular_evolucion_asistencia(periodo, fecha_hoy, filtros_evo, curso_ids)
    alertas_por_nivel = calcular_alertas_por_nivel(periodo, fecha_hoy, filtros_apn, curso_ids)
    tendencia_alertas = calcular_tendencia_alertas(periodo, fecha_hoy, filtros_ten, curso_ids)
    justificaciones = calcular_justificaciones(periodo, fecha_hoy, filtros_just, curso_ids)
    actividad_reciente = calcular_actividad_reciente(periodo, fecha_hoy, filtros_act, curso_ids)

    # 3. Catálogos y estado activo para que el frontend pueda renderizar los selectores
    opciones_filtros = obtener_opciones_filtros(
        periodo.pk if periodo else None,
        fecha_hoy,
        filtros_ag=filtros_ag,
        filtros_evo=filtros_evo,
        filtros_apn=filtros_apn,
        filtros_ten=filtros_ten,
        filtros_just=filtros_just,
        filtros_act=filtros_act,
        curso_ids=curso_ids,
    )

    contexto = {
        "page_title": "Monitoreo",
        "fecha_hoy": fecha_hoy,
        **preparar_dashboard(fecha_hoy, curso_ids),
        **justificaciones,
        "actividad_reciente": actividad_reciente,
        # Sobrescribir con los datos filtrados:
        "asistencia_general": asistencia_general,
        "evolucion_asistencia": evolucion_asistencia,
        "alertas_por_nivel": alertas_por_nivel,
        "tendencia_alertas": tendencia_alertas,
        "filtros_monitoreo": opciones_filtros,
        # Niveles configurados: colorean tarjetas, gráficos y leyenda (monitoreo-config.js)
        "niveles_asistencia": [
            {"nombre": nivel.nombre, "desde": float(nivel.umbral_minimo), "color": nivel.color}
            for nivel in Estado.objects.order_by("-umbral_minimo")
        ],
    }
    return render(request, "monitoreo/base.html", contexto)