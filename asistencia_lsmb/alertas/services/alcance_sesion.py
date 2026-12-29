"""Qué cursos y alumnos ve, y qué puede hacer, quien hace una solicitud.

Es el único punto del que dependen los módulos para filtrar por curso: la vista pide `alcance_o_denegar(request)` y
usa sus métodos, sin mirar roles, cuentas ni nombres. Todo se resuelve en el servidor, así que cambiar la URL o
enviar otro id por POST no amplía lo que se ve.

Los alumnos visibles son los de matrícula activa (fecha_termino nula o posterior a hoy) en un curso del alcance. Con
alcance "todos" no se filtra, y entonces también se ven los alumnos que no tienen matrícula.
"""
from django.core.exceptions import PermissionDenied
from django.http import Http404

from academico.models import Alumno, Curso
from alertas.queries.alcance_queries import (
    curso_del_alumno_en_periodo,
    cursos_en_alcance,
    tiene_permiso,
    ve_todos_los_cursos,
)
from alertas.queries.matricula_queries import matriculas_activas
from alertas.services.identidad import funcionario_actual


class AlcanceSesion:
    """Lo que ve y puede hacer una sesión. `funcionario` es quien inició sesión."""

    def __init__(self, funcionario):
        self.funcionario = funcionario

    def ve_todos(self):
        """True si el rol de la sesión tiene alcance "todos"."""
        return ve_todos_los_cursos(self.funcionario)

    def puede(self, codigo):
        """True si el rol de la sesión tiene el permiso `codigo`."""
        return tiene_permiso(self.funcionario, codigo)

    def cursos(self, periodo):
        """QuerySet de los cursos del período (instancia, id o None) que ve la sesión."""
        if periodo is None:
            return Curso.objects.none()
        return cursos_en_alcance(self.funcionario, periodo)

    def alumnos(self, periodo, hoy=None):
        """QuerySet de los alumnos que ve la sesión en el período (ver el docstring del módulo)."""
        if self.ve_todos():
            return Alumno.objects.all()
        if periodo is None:
            return Alumno.objects.none()
        matriculas = matriculas_activas(hoy).filter(periodo=periodo, curso__in=self.cursos(periodo))
        return Alumno.objects.filter(pk__in=matriculas.values("alumno_id"))

    # --- Filtrado de querysets y consultas por objeto, para los módulos que listan o abren cursos y alumnos ---

    def filtrar_cursos(self, cursos, periodo):
        """Restringe un QuerySet de Curso a los que ve la sesión en el período (instancia, id o None).

        Con alcance "todos" lo devuelve tal cual, así que el comportamiento de ese rol no cambia.
        """
        if self.ve_todos():
            return cursos
        return cursos.filter(pk__in=self.cursos(periodo).values("pk"))

    def curso_ids(self, periodo):
        """Ids de los cursos que ve la sesión en el período, o None si ve todos (None = sin restricción)."""
        if self.ve_todos():
            return None
        return set(self.cursos(periodo).values_list("pk", flat=True))

    def filtrar_alumnos(self, alumnos, periodo, hoy=None):
        """Restringe un QuerySet de Alumno a los que ve la sesión en el período (ver `alumnos`)."""
        if self.ve_todos():
            return alumnos
        return alumnos.filter(pk__in=self.alumnos(periodo, hoy).values("pk"))

    def filtrar_por_alumno(self, queryset, periodo, hoy=None):
        """Restringe un QuerySet con clave `alumno` (justificaciones, alertas…) a los alumnos que ve la sesión."""
        if self.ve_todos():
            return queryset
        return queryset.filter(alumno__in=self.alumnos(periodo, hoy).values("pk"))

    def ve_curso(self, curso):
        """True si el curso está entre los que ve la sesión en el período del propio curso."""
        if self.ve_todos():
            return True
        return self.cursos(curso.periodo_id).filter(pk=curso.pk).exists()

    def ve_alumno(self, alumno, periodo, hoy=None):
        """True si la sesión puede abrir la ficha del alumno: su curso del período está en el alcance.

        Usa la misma regla que Alertas (`curso_del_alumno_en_periodo`): la matrícula activa y, si no hay, la más
        reciente del período. Así quien ve la alerta de un alumno que ya dejó el curso puede abrir su ficha, y
        quien lo perdió por traslado a un curso ajeno ya no. Es más amplia que `alumnos`, que lista solo activos.
        """
        if self.ve_todos():
            return True
        if periodo is None:
            return False
        curso = curso_del_alumno_en_periodo(alumno, periodo, hoy)
        return curso is not None and self.cursos(periodo).filter(pk=curso.pk).exists()

    def exigir_curso(self, curso):
        """Responde 404 si la sesión no ve el curso: no se distingue «no existe» de «no es tuyo»."""
        if not self.ve_curso(curso):
            raise Http404("Curso no encontrado.")

    def exigir_alumno(self, alumno, periodo, hoy=None):
        """Responde 404 si la sesión no ve al alumno en el período."""
        if not self.ve_alumno(alumno, periodo, hoy):
            raise Http404("Alumno no encontrado.")


def alcance_de_sesion(request):
    """El `AlcanceSesion` de la solicitud, o None si la sesión no es de un funcionario con acceso activo."""
    funcionario = funcionario_actual(request)
    return AlcanceSesion(funcionario) if funcionario is not None else None


def alcance_o_denegar(request):
    """Como `alcance_de_sesion`, pero responde 403 (PermissionDenied) si la sesión no tiene acceso."""
    alcance = alcance_de_sesion(request)
    if alcance is None:
        raise PermissionDenied("Tu cuenta no tiene acceso a esta sección.")
    return alcance
