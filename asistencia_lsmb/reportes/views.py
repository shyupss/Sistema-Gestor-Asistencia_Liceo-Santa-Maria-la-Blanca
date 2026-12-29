from django.core.paginator import Paginator
from django.http import FileResponse, Http404, HttpResponseBadRequest
from django.shortcuts import render
from django.utils import timezone

from alertas.services.alcance_sesion import alcance_o_denegar
from reportes.queries.reportes_query import obtener_cursos, obtener_periodos
from reportes.services.alcance_reportes import reportes_visibles
from reportes.models import ReporteGenerado
from reportes.services.reportes_service import (
    generar_planilla_excel,
    generar_reporte_resumen_excel,
    describir_alcance_cursos,
    nombre_rango,
    preparar_tabla_vista_previa,
    preparar_vista_previa,
    resolver_filtros,
)

TIPOS_REPORTE = [
    ("planilla", "Planilla de asistencia", "Resumen por curso", "layout-grid"),
    ("mensual", "Reporte mensual", "Detalle por mes del período", "calendar-days"),
    ("semestral", "Resumen por período", "Indicadores por curso", "calendar-search"),
]


def pagina_reportes(request):
    alcance = alcance_o_denegar(request)
    fecha_hoy = timezone.localdate()
    reporte_seleccionado = request.GET.get("reporte", "planilla")
    if reporte_seleccionado not in {tipo for tipo, *_ in TIPOS_REPORTE}:
        reporte_seleccionado = "planilla"
    periodos = obtener_periodos()
    periodo, semestre, cursos, cursos_seleccionados = resolver_filtros(
        request,
        periodos,
        alcance,
    )
    vista_previa = preparar_vista_previa(
        periodo,
        semestre,
        cursos,
        cursos_seleccionados,
    )
    encabezados, filas = preparar_tabla_vista_previa(
        reporte_seleccionado,
        periodo,
        cursos_seleccionados,
        vista_previa,
    )
    paginator = Paginator(
        reportes_visibles(alcance, periodos).select_related("generado_por", "periodo"),
        10,
    )
    pagina_reportes = paginator.get_page(request.GET.get("page"))
    # Mantiene los filtros actuales al navegar entre páginas del historial.
    parametros_paginacion = request.GET.copy()
    parametros_paginacion.pop("page", None)
    pagina_anterior_url = pagina_siguiente_url = None
    if pagina_reportes.has_previous():
        parametros_paginacion["page"] = pagina_reportes.previous_page_number()
        pagina_anterior_url = f"?{parametros_paginacion.urlencode()}"
    if pagina_reportes.has_next():
        parametros_paginacion["page"] = pagina_reportes.next_page_number()
        pagina_siguiente_url = f"?{parametros_paginacion.urlencode()}"

    contexto = {
        **vista_previa,
        "page_title": "Reportes",
        "fecha_hoy": fecha_hoy,
        "reporte_seleccionado": reporte_seleccionado,
        "tipos_reporte": TIPOS_REPORTE,
        "periodos": periodos,
        "periodo_seleccionado": periodo,
        "semestre_seleccionado": semestre,
        "cursos": cursos,
        "cursos_seleccionados": cursos_seleccionados,
        "encabezados": encabezados,
        "filas": filas,
        "hay_datos": bool(cursos_seleccionados),
        "mensaje_vacio": (
            "Selecciona al menos un curso para ver la información."
            if not cursos_seleccionados
            else "No hay alumnos para mostrar en los cursos seleccionados."
        ),
        "reportes_generados": pagina_reportes,
        "pagina_anterior_url": pagina_anterior_url,
        "pagina_siguiente_url": pagina_siguiente_url,
    }
    return render(request, "reportes/base.html", contexto)


def generar_reporte(request):
    if request.method != "POST":
        return HttpResponseBadRequest("Método no permitido.")
    alcance = alcance_o_denegar(request)

    tipo = request.POST.get("reporte", "")
    formato = request.POST.get("formato", "Excel")
    if tipo not in {"planilla", "mensual", "semestral"} or formato != "Excel":
        return HttpResponseBadRequest("El tipo de reporte o formato no está disponible.")

    periodos = obtener_periodos()
    periodo, semestre, cursos, cursos_seleccionados = resolver_filtros(
        request,
        periodos,
        alcance,
    )
    if periodo is None:
        return HttpResponseBadRequest("Debes seleccionar un período académico.")

    # Pedir un curso del período que la sesión no ve responde 404, en vez de generar otra cosa en silencio.
    cursos_periodo = obtener_cursos(periodo)
    ajenos = {str(curso.pk) for curso in cursos_periodo} - {str(curso.pk) for curso in cursos}
    if ajenos.intersection(request.POST.getlist("curso")):
        raise Http404("Curso no encontrado.")

    if not cursos_seleccionados:
        return HttpResponseBadRequest("Debes seleccionar al menos un curso.")

    # Recalcula la vista previa con los filtros recibidos antes de generar el archivo.
    vista_previa = preparar_vista_previa(
        periodo,
        semestre,
        cursos,
        cursos_seleccionados,
    )
    cursos_incluidos = cursos_seleccionados
    resumen_cursos = describir_alcance_cursos(
        cursos_incluidos,
        cursos_periodo,  # el archivo dice «1 de 12» y no «Todos» cuando solo cubre el alcance de un profesor
    )
    if tipo == "planilla":
        archivo = generar_planilla_excel(
            periodo,
            semestre,
            vista_previa,
            cursos_incluidos,
            resumen_cursos,
        )
    else:
        archivo = generar_reporte_resumen_excel(
            tipo,
            periodo,
            semestre,
            vista_previa,
            cursos_incluidos,
            resumen_cursos,
        )

    nombre = (
        f"{dict(ReporteGenerado.TIPOS)[tipo]} "
        f"{periodo.anio} - {nombre_rango(semestre)}"
    )
    reporte = ReporteGenerado(
        nombre=nombre,
        tipo=tipo,
        periodo=periodo,
        semestre=semestre,
        cursos_ids=[curso.pk for curso in cursos_incluidos],
        filtros={
            "anio": str(periodo.anio),
            "semestre": semestre,
            "formato": formato,
            "cursos_total": len(cursos_periodo),
            "todos_los_cursos": {
                curso.pk for curso in cursos_incluidos
            } == {curso.pk for curso in cursos_periodo},
        },
        estado="completado",
        generado_por=alcance.funcionario,
    )
    # Guarda el archivo junto al historial para permitir su descarga posterior.
    reporte.archivo.save(archivo.name, archivo, save=True)

    reporte.archivo.open("rb")
    return FileResponse(
        reporte.archivo.file,
        as_attachment=True,
        filename=archivo.name,
        content_type=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
    )
