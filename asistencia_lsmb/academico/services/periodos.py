"""Períodos académicos: se crean siempre con los cursos base del liceo.

El liceo tiene cada año los mismos 12 cursos (I a IV medio, grupos A, B y C), así que al crear un período
académico se crean también esos cursos, sin profesor jefe. Después se pueden agregar y quitar como cualquier curso.
"""
import datetime

from django.db import transaction

from academico.models import Curso, PeriodoAcademico

NIVELES_BASE = (1, 2, 3, 4)  # I a IV medio
GRUPOS_BASE = ("A", "B", "C")


def crear_cursos_base(periodo):
    """Crea en `periodo` los cursos base que falten (sin profesor jefe) y devuelve cuántos creó."""
    creados = 0
    for nivel in NIVELES_BASE:
        for grupo in GRUPOS_BASE:
            _, creado = Curso.objects.get_or_create(periodo=periodo, nivel=nivel, grupo=grupo)
            creados += int(creado)
    return creados


@transaction.atomic
def asegurar_periodo(anio):
    """Devuelve (período, creado) del año; si lo crea, le crea también los cursos base.

    Un período que ya existe no se toca: los cursos que se hayan quitado no se vuelven a crear.
    """
    periodo, creado = PeriodoAcademico.objects.get_or_create(
        anio=anio,
        defaults={"fecha_inicio": datetime.date(anio, 3, 1), "fecha_fin": datetime.date(anio, 12, 31)},
    )
    if creado:
        crear_cursos_base(periodo)
    return periodo, creado


def motivos_para_conservar_curso(curso):
    """Razones por las que el curso no se puede eliminar sin borrar datos con él; [] si se puede.

    Eliminar un curso borra en cascada sus matrículas, sus pases de lista y el historial de notificaciones,
    así que solo se permite cuando no tiene nada de eso. Las asignaciones de funcionarios sí se van con él.
    """
    motivos = []
    matriculas = curso.matriculas.count()
    if matriculas:
        motivos.append(f"tiene {matriculas} alumno(s) matriculado(s)")
    if curso.paso_lista_set.exists():
        motivos.append("tiene pases de lista registrados")
    if curso.notificaciones_curso.exists():
        motivos.append("aparece en notificaciones ya enviadas")
    return motivos
