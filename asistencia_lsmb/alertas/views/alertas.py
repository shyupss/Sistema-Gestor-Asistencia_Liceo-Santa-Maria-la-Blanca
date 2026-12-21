"""Vista de la lista de alertas (H8).

Contrato de parámetros GET
--------------------------
Todos son opcionales. Un valor ausente o inválido se reemplaza por el valor
por defecto (sin error).

    nivel     id de un nivel (Estado), repetible (?nivel=1&nivel=3). Por defecto: ninguno (todos los niveles).
              Se ignora lo que no es un entero o no es un nivel que ofrece el filtro: los que emiten alerta y los
              que, aunque ya no emitan, aún tienen alertas vigentes.
    curso     "todos" | id del Curso, entre los cursos que ve el funcionario  por defecto: "todos"
    rango     "30d" | "7d" | "mes" | "semana" | "todas"  por defecto: "30d"
              30d/7d   -> día de creación >= hoy - N días
              mes      -> día de creación >= día 1 del mes actual
              semana   -> día de creación >= lunes de la semana actual
              todas    -> sin límite de fecha (incluye las vigentes más antiguas)
    orden     "recientes" | "antiguos"           por defecto: "recientes"
              Ordena por (fecha de creación, id) para que el orden sea estable.
    per_page  9 | 18 | 27                        por defecto: 9
    page      entero >= 1                        por defecto: 1 (fuera de rango -> última página)

Al aplicar un filtro, `page` se descarta: el form es GET y `page` no es campo
del form. Las pastillas de nivel (filtro-niveles.html) envían ese mismo form con un
campo `nivel` por cada nivel activo.

Qué se muestra lo decide alertas/services/listado_alertas.py (alcance del funcionario, filtros, orden y
conteos de las pastillas); aquí solo se leen los parámetros, se pagina y se arma el contexto.
"""
import json

from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone

from alertas.models import Alerta
from alertas.queries.periodo_queries import periodo_actual
from alertas.services.alertas_service import (
    AlertaCerrada,
    AlertaError,
    AlertaYaRevisada,
    FueraDeAlcance,
    NotaInvalida,
    SinPermiso,
    marcar_revisada,
)
from alertas.services.identidad import funcionario_actual
from alertas.services.listado_alertas import armar_listado
from alertas.services.tarjetas_alerta import tarjetas_alerta


OPCIONES_POR_PAGINA = [9, 18, 27]

# Opciones de los selectores: pares (valor que viaja en la URL, etiqueta visible).
# La primera opción de cada lista es el valor por defecto. Las opciones de curso salen de la BD
# (cursos que ve el funcionario): las arma armar_listado.
OPCIONES_RANGO = [
    ("30d", "Últimos 30 días"),
    ("7d", "Últimos 7 días"),
    ("mes", "Este mes"),
    ("semana", "Esta semana"),
    ("todas", "Todas las vigentes"),
]
OPCIONES_ORDEN = [
    ("recientes", "Recientes primero"),
    ("antiguos", "Antiguos primero"),
]


def _seleccion(request, parametro, opciones):
    """Devuelve el valor de `parametro` si es uno de los valores válidos; si no, el primero."""
    valor = request.GET.get(parametro)
    valores = [v for v, _ in opciones]
    return valor if valor in valores else valores[0]


def _por_pagina(request):
    """Lee `per_page` del GET; si no es un entero de OPCIONES_POR_PAGINA usa el primero."""
    try:
        valor = int(request.GET.get("per_page", ""))
    except ValueError:
        return OPCIONES_POR_PAGINA[0]
    return valor if valor in OPCIONES_POR_PAGINA else OPCIONES_POR_PAGINA[0]


def _niveles_pedidos(request):
    """Ids pedidos en `?nivel=` (repetible): solo enteros, sin repetidos.

    Que sean niveles que ofrece el filtro lo decide armar_listado, que ignora el resto.
    """
    ids = set()
    for valor in request.GET.getlist("nivel"):
        try:
            ids.add(int(valor))
        except ValueError:
            continue
    return ids


def _paginas_visibles(paginator, page_obj):
    return [
        None if p == paginator.ELLIPSIS else p
        for p in paginator.get_elided_page_range(page_obj.number, on_each_side=1, on_ends=1)
    ]


def pagina_alertas(request):
    fecha_hoy = timezone.localdate()

    rango_actual = _seleccion(request, "rango", OPCIONES_RANGO)
    orden_actual = _seleccion(request, "orden", OPCIONES_ORDEN)
    listado = armar_listado(
        funcionario_actual(request), periodo_actual(fecha_hoy),
        curso=request.GET.get("curso"), rango=rango_actual, orden=orden_actual,
        niveles=_niveles_pedidos(request), hoy=fecha_hoy,
    )

    per_page = _por_pagina(request)
    paginator = Paginator(listado.alertas, per_page)
    page_obj = paginator.get_page(request.GET.get("page"))
    # Solo se arman las tarjetas de la página que se muestra.
    page_obj.object_list = tarjetas_alerta(page_obj.object_list)

    contexto = {
        "page_title": "Alertas",
        "fecha_hoy": fecha_hoy,
        "page_obj": page_obj,
        "paginas": _paginas_visibles(paginator, page_obj),
        "per_page": per_page,
        "opciones_por_pagina": OPCIONES_POR_PAGINA,
        "niveles_filtros": listado.niveles,
        # Ids de los niveles activos, en orden de gravedad (sin ninguno: todos los niveles)
        "niveles_activos": listado.niveles_activos,
        # Selectores
        "opciones_curso": listado.opciones_curso,
        "opciones_rango": OPCIONES_RANGO,
        "opciones_orden": OPCIONES_ORDEN,
        "curso_actual": listado.curso_actual,
        "rango_actual": rango_actual,
        "orden_actual": orden_actual,
    }
    return render(request, "alertas/base.html", contexto)


# Error del servicio -> (status HTTP, código de error de la respuesta).
ERRORES_REVISION = [
    (SinPermiso, 403, "sin_permiso"),
    (FueraDeAlcance, 403, "fuera_de_alcance"),
    (AlertaCerrada, 409, "alerta_cerrada"),
    (AlertaYaRevisada, 409, "ya_revisada"),
    (NotaInvalida, 400, "nota_invalida"),
]


def _error(status, codigo):
    return JsonResponse({"ok": False, "error": codigo}, status=status)


def _leer_nota(request):
    """`nota` del cuerpo, en JSON (application/json) o formulario; None si no viene.

    ValueError si el JSON está mal formado o no es un objeto.
    """
    if request.content_type == "application/json":
        datos = json.loads(request.body)
        if not isinstance(datos, dict):
            raise ValueError("El cuerpo JSON debe ser un objeto.")
        return datos.get("nota")
    return request.POST.get("nota")


def revisar_alerta(request, alerta_id):
    """POST /alertas/<alerta_id>/revisar/: marca la alerta como revisada por el funcionario actual.

    Cuerpo en JSON (application/json) o como formulario, con `nota` opcional.
    Todas las respuestas son JSON:
    - 200 {"ok": true, "alerta": {"id", "revisada", "fecha_revision" (ISO),
      "funcionario_revisa" (nombre), "nota"}}
    - 405 "metodo_no_permitido" (solo se acepta POST)
    - 401 "sin_funcionario"
    - 404 "no_encontrada"
    - 403 "sin_permiso" o "fuera_de_alcance"
    - 409 "alerta_cerrada" o "ya_revisada"
    - 400 "nota_invalida", o "solicitud_invalida" si el JSON viene mal formado
    Las verificaciones van en ese orden: método, funcionario, alerta, cuerpo y servicio.

    CSRF: el middleware CSRF está activo, así que el fetch debe enviar la
    cabecera X-CSRFToken.
    Autenticación: hasta que exista el login, la vista no tiene autenticación.
    El funcionario sale de FUNCIONARIO_REVISOR_PRUEBA_EMAIL (ver
    alertas/services/identidad.py); con la variable vacía responde 401 a todos.
    """
    if request.method != "POST":
        respuesta = _error(405, "metodo_no_permitido")
        respuesta["Allow"] = "POST"
        return respuesta
    funcionario = funcionario_actual(request)
    if funcionario is None:
        return _error(401, "sin_funcionario")
    alerta = Alerta.objects.filter(pk=alerta_id).first()
    if alerta is None:
        return _error(404, "no_encontrada")
    try:
        nota = _leer_nota(request)
    except ValueError:
        return _error(400, "solicitud_invalida")
    try:
        alerta = marcar_revisada(alerta, funcionario, nota)
    except AlertaError as exc:
        for clase, status, codigo in ERRORES_REVISION:
            if isinstance(exc, clase):
                return _error(status, codigo)
        raise
    return JsonResponse({"ok": True, "alerta": {
        "id": alerta.pk,
        "revisada": alerta.revisada,
        "fecha_revision": timezone.localtime(alerta.fecha_revision).isoformat(),
        "funcionario_revisa": alerta.funcionario_revisa.nombre,
        "nota": alerta.nota,
    }})