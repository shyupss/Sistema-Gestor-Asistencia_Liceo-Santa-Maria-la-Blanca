"""Identidad ficticia de «Ver como»: un rol y unos cursos, sin fila en la base de datos.

Hace de funcionario ante el resto del sistema: `tiene_permiso`, `ve_todos_los_cursos` y `cursos_en_alcance` (en
alertas/queries/alcance_queries.py) la reconocen y deciden con el rol y los cursos elegidos, no con una cuenta. Nadie
la guarda ni la envía por correo: solo vive durante la solicitud.
"""
import datetime

# Para la campana: todo lo que haya sin revisar cuenta como «nuevo», como lo vería quien recién entra.
_SIN_VISTO = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)


class FuncionarioSimulado:
    es_simulado = True
    pk = None  # no existe en la base: cualquier intento de escribir sobre «él» no encuentra nada
    activo = True
    email = ""
    alertas_vistas_hasta = _SIN_VISTO

    def __init__(self, rol, curso_ids, real):
        self.rol = rol
        self.curso_ids = frozenset(curso_ids)
        self.real = real  # el funcionario que inició sesión de verdad
        self.nombre = f"Simulación: {rol.nombre}"

    def __repr__(self):
        return f"<FuncionarioSimulado rol={self.rol.nombre!r} cursos={sorted(self.curso_ids)}>"


def es_simulado(funcionario):
    """True si `funcionario` es una identidad de «Ver como» (y no un Funcionario de la base de datos)."""
    return getattr(funcionario, "es_simulado", False) is True
