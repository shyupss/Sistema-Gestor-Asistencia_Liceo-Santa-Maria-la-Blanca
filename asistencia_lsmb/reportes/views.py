from django.http import FileResponse, HttpResponseBadRequest
from django.shortcuts import render
from django.utils import timezone

from reportes.queries.reportes_query import obtener_periodos
from reportes.models import ReporteGenerado
from reportes.services.reportes_service import (
    generar_planilla_excel,
    generar_reporte_resumen_excel,
    nombre_rango,
    preparar_vista_previa,
    resolver_filtros,
)

TIPOS_REPORTE = [
    ("planilla", "Planilla de asistencia", "Resumen por curso", "layout-grid"),
    ("mensual", "Reporte mensual", "Detalle por mes del semestre", "calendar-days"),
    ("semestral", "Resumen por período", "Indicadores por curso", "calendar-search"),
]


def pagina_reportes(request):
    fecha_hoy = timezone.localdate()
    reporte_seleccionado = request.GET.get("reporte", "planilla")
    if reporte_seleccionado not in {tipo for tipo, *_ in TIPOS_REPORTE}:
        reporte_seleccionado = "planilla"
    periodos = obtener_periodos()
    periodo, semestre, cursos, cursos_seleccionados = resolver_filtros(
        request,
        periodos,
    )
    vista_previa = preparar_vista_previa(
        periodo,
        semestre,
        cursos,
        cursos_seleccionados,
    )

    contexto = {
        "page_title": "Reportes",
        "fecha_hoy": fecha_hoy,
        "reporte_seleccionado": reporte_seleccionado,
        "tipos_reporte": TIPOS_REPORTE,
        "periodos": periodos,
        "periodo_seleccionado": periodo,
        "semestre_seleccionado": semestre,
        "cursos": cursos,
        "cursos_seleccionados": cursos_seleccionados,
        "encabezados": ["Curso", "Profesor jefe", "Alumnos", "Días trab.", "% asist.", "Estado"],
        "hay_datos": bool(vista_previa["filas"]),
        "reportes_generados": ReporteGenerado.objects.select_related(
            "generado_por",
            "periodo",
        ).all(),
        **vista_previa,
    }
    return render(request, "reportes/base.html", contexto)


def generar_reporte(request):
    if request.method != "POST":
        return HttpResponseBadRequest("Método no permitido.")

    tipo = request.POST.get("reporte", "")
    formato = request.POST.get("formato", "Excel")
    if tipo not in {"planilla", "mensual", "semestral"} or formato != "Excel":
        return HttpResponseBadRequest("El tipo de reporte o formato no está disponible.")

    periodos = obtener_periodos()
    periodo, semestre, cursos, cursos_seleccionados = resolver_filtros(
        request,
        periodos,
    )
    if periodo is None:
        return HttpResponseBadRequest("Debes seleccionar un período académico.")

    if not cursos_seleccionados:
        return HttpResponseBadRequest("Debes seleccionar al menos un curso.")

    vista_previa = preparar_vista_previa(
        periodo,
        semestre,
        cursos,
        cursos_seleccionados,
    )
    cursos_incluidos = cursos_seleccionados
    if tipo == "planilla":
        archivo = generar_planilla_excel(
            periodo,
            semestre,
            vista_previa,
            cursos_incluidos,
        )
    else:
        archivo = generar_reporte_resumen_excel(
            tipo,
            periodo,
            semestre,
            vista_previa,
            cursos_incluidos,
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
        },
        estado="completado",
    )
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
