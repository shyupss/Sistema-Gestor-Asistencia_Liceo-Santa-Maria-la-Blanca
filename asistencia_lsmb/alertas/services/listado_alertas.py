"""Listado de alertas (/alertas/): qué alertas vigentes ve un funcionario, con sus filtros, orden y conteos.

La vista solo lee los parámetros GET, arma las opciones de los selectores con los
valores que entrega este módulo y pagina; aquí se decide qué se muestra.

- Alcance: solo los cursos que ve el funcionario (cursos_en_alcance). Sin funcionario
  o sin período no hay alertas.
- Curso: el id de un curso del alcance (como texto) o "todos". Cualquier otro valor
  equivale a "todos".
- Rango: sobre el día local de creación de la alerta. "30d" (por defecto) y "7d" cuentan
  desde hoy menos N días, "mes" desde el día 1, "semana" desde el lunes y "todas" no
  limita (las alertas vigentes más antiguas no se pierden). Un valor desconocido
  equivale a "30d".
- Orden: "recientes" (por defecto) o "antiguos", por fecha de creación y luego id.
- Niveles: ids de Estado. Se ignoran los que no ofrece el filtro (niveles_del_filtro).
  Sin ninguno activo se muestran todos.
- Las cuentas de las pastillas respetan alcance, curso y rango, pero no el filtro de
  niveles: así, con un nivel activo, las demás pastillas siguen mostrando cuántas
  alertas sumarían.
"""
import datetime
from dataclasses import dataclass

from django.utils import timezone

from academico.models import Curso
from alertas.queries.alcance_queries import cursos_en_alcance
from alertas.queries.alerta_queries import (
    alertas_vigentes,
    con_estado_anterior,
    cuentas_por_estado,
    niveles_del_filtro,
)
from alertas.services.colores_nivel import clases_pastilla

CURSO_TODOS = "todos"
RANGO_POR_DEFECTO = "30d"
ORDEN_POR_DEFECTO = "recientes"
ORDEN_ANTIGUOS = "antiguos"


@dataclass
class Listado:
    """Resultado de armar_listado.

    alertas           QuerySet filtrado y ordenado, con `estado_anterior_id` anotado (sin evaluar)
    niveles           pastillas, del más grave al más leve: {id, nombre, color, cuenta, activo, clases}
    niveles_activos   ids de los niveles activos, del más grave al más leve
    opciones_curso    pares (valor, etiqueta) del selector de curso; el primero es "todos"
    curso_actual      valor efectivo del curso ("todos" o el id como texto)
    """

    alertas: object
    niveles: list
    niveles_activos: list
    opciones_curso: list
    curso_actual: str


def fecha_desde(rango, hoy):
    """Primer día (date) que incluye el rango, o None si no limita ("todas")."""
    if rango == "todas":
        return None
    if rango == "7d":
        return hoy - datetime.timedelta(days=7)
    if rango == "mes":
        return hoy.replace(day=1)
    if rango == "semana":
        return hoy - datetime.timedelta(days=hoy.weekday())  # lunes
    return hoy - datetime.timedelta(days=30)  # "30d" y cualquier valor desconocido


def opciones_curso(cursos):
    """[("todos", "Todos los cursos"), ("<id>", "IV° Medio B"), ...] de un QuerySet de cursos, por (nivel, grupo)."""
    cursos = cursos.order_by("nivel", "grupo", "pk")
    return [(CURSO_TODOS, "Todos los cursos")] + [
        (str(curso.pk), f"{curso.nivel_romano}° Medio {curso.grupo}") for curso in cursos
    ]


def armar_listado(
    funcionario, periodo, curso=None, rango=RANGO_POR_DEFECTO, orden=ORDEN_POR_DEFECTO,
    niveles=(), hoy=None,
):
    """Arma el listado de alertas de `funcionario` en `periodo` (ver el docstring del módulo).

    `niveles` es un iterable de ids (enteros) de Estado; `hoy` por defecto es timezone.localdate().
    """
    hoy = hoy or timezone.localdate()
    if funcionario is None or periodo is None:
        alcance = Curso.objects.none()
    else:
        alcance = cursos_en_alcance(funcionario, periodo)

    opciones = opciones_curso(alcance)
    curso_actual = str(curso) if str(curso) in {valor for valor, _ in opciones} else CURSO_TODOS
    base = alertas_vigentes(
        periodo, cursos=alcance if curso_actual == CURSO_TODOS else [int(curso_actual)], hoy=hoy,
    )
    desde = fecha_desde(rango, hoy)
    if desde is not None:
        base = base.filter(fecha_creacion__date__gte=desde)

    cuentas = cuentas_por_estado(base)
    estados = niveles_del_filtro(cuentas)
    ofrecidos = {estado.pk for estado in estados}
    activos = {nivel for nivel in niveles if nivel in ofrecidos}

    alertas = base.filter(estado_id__in=activos) if activos else base
    if orden == ORDEN_ANTIGUOS:
        alertas = alertas.order_by("fecha_creacion", "pk")
    else:
        alertas = alertas.order_by("-fecha_creacion", "-pk")

    return Listado(
        alertas=con_estado_anterior(alertas),
        niveles=[
            {
                "id": estado.pk, "nombre": estado.nombre, "color": estado.color,
                "cuenta": cuentas.get(estado.pk, 0), "activo": estado.pk in activos,
                "clases": clases_pastilla(estado.color),
            }
            for estado in estados
        ],
        niveles_activos=[estado.pk for estado in estados if estado.pk in activos],
        opciones_curso=opciones,
        curso_actual=curso_actual,
    )
