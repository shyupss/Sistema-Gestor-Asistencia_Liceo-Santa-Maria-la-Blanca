"""Qué reportes generados puede ver y descargar una sesión."""
from alertas.funcionario_simulado import es_simulado
from reportes.models import ReporteGenerado


def reportes_visibles(alcance, periodos):
    """QuerySet del historial que ve la sesión.

    Solo incluye los reportes generados por la sesión. Además, el archivo trae datos de cada curso, así que todos los
    cursos incluidos deben estar dentro del alcance de la sesión. Con «Ver como» se usan los reportes de la persona real,
    limitados a los cursos simulados: la identidad simulada no existe en la base de datos.
    """
    funcionario = alcance.funcionario
    autor = funcionario.real if es_simulado(funcionario) else funcionario
    reportes = ReporteGenerado.objects.filter(generado_por=autor)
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
