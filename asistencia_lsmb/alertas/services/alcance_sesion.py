"""Qué cursos y alumnos ve, y qué puede hacer, quien hace una solicitud.

Es el único punto del que dependen los módulos para filtrar por curso: la vista pide `alcance_o_denegar(request)` y
usa sus métodos, sin mirar roles, cuentas ni nombres. Todo se resuelve en el servidor, así que cambiar la URL o
enviar otro id por POST no amplía lo que se ve.

Los alumnos visibles son los de matrícula activa (fecha_termino nula o posterior a hoy) en un curso del alcance. Con
alcance "todos" no se filtra, y entonces también se ven los alumnos que no tienen matrícula.
"""
from django.core.exceptions import PermissionDenied

from academico.models import Alumno, Curso
from alertas.queries.alcance_queries import cursos_en_alcance, tiene_permiso, ve_todos_los_cursos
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
