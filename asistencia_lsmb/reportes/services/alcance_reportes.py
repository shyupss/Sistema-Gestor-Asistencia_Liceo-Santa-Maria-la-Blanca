"""Qué reportes generados puede ver y descargar una sesión."""
from reportes.models import ReporteGenerado


def reportes_visibles(alcance, periodos):
    """QuerySet del historial que ve la sesión.

    Con alcance "todos", el historial completo. Si no, solo los reportes en que TODOS los cursos incluidos están en su
    alcance: el archivo trae los datos de cada curso, así que bastaría uno ajeno para filtrar alumnos de otro curso.
    """
    reportes = ReporteGenerado.objects.all()
    if alcance.ve_todos():
        return reportes
    visibles = set()
    for periodo in periodos:
        visibles |= alcance.curso_ids(periodo)
    # Se compara en Python: `contained_by` de JSONField no existe en todas las bases de datos.
    permitidos = [
        pk for pk, cursos_ids in reportes.values_list("pk", "cursos_ids")
        if cursos_ids and set(cursos_ids) <= visibles
    ]
    return reportes.filter(pk__in=permitidos)
