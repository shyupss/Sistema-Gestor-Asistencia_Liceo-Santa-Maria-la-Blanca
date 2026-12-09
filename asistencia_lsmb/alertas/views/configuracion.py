from django.shortcuts import render
from django.urls import reverse

# --------------------------------------------------------------------
# BLOQUE DE PRUEBAS
# TODO(backend): reemplazar todo este bloque por datos reales.
# Hoy el modelo NO tiene: período de envío, destinatarios generales,
# "notificar a" por funcionario ni las opciones mensuales "primer/último
# día hábil" (ConfigGeneral solo guarda modo, día de la semana y día del mes).
# --------------------------------------------------------------------

# Catálogos de solo lectura (chips y menús).
# TODO(backend): roles y funcionarios activos desde la BD.
CATALOGO_PRUEBA = {
    "roles": [
        {"id": 1, "nombre": "Inspectoría"},
        {"id": 2, "nombre": "Director general"},
        {"id": 3, "nombre": "Profesor/a jefe"},
    ],
    "funcionarios": [
        {"id": 1, "nombre": "Juan Pablo Díaz Caroca", "cargo": "Director general"},
        {"id": 2, "nombre": "María González Rojas", "cargo": "Inspectora"},
    ],
}

# Lo que se edita y se guarda. Roles y funcionarios van como ids del catálogo.
# `color` es el nombre de la familia de la paleta (igual que Estado.color).
CONFIG_PRUEBA = {
    "periodo": {"desde": "2026-03-01", "hasta": "2026-12-01"},  # ISO (AAAA-MM-DD)
    "destinatarios": {
        "roles": [1, 2],
        "funcionarios": [1],
        "correos": ["direccion@lsmb.cl"],
    },
    "frecuencia": {
        "modo": "semanal",             # "diario" | "semanal" | "mensual"
        "dia_semana": 1,               # 1 = lunes ... 5 = viernes (solo semanal)
        "mensual_tipo": "primer_habil",  # "primer_habil" | "ultimo_habil" | "dia_mes" (solo mensual)
        "dia_mes": 1,                  # 1-31, 31 = último día de cada mes (solo mensual con "dia_mes")
    },
    "meta": 85,
    "niveles": [
        {"id": 1, "nombre": "Crítico", "desde": 0, "color": "rojo", "emite_alerta": True,
         "notificar": {"roles": [1, 2], "funcionarios": []}},
        {"id": 2, "nombre": "Atención", "desde": 75, "color": "amarillo", "emite_alerta": True,
         "notificar": {"roles": [3], "funcionarios": []}},
        {"id": 3, "nombre": "Adecuado", "desde": 85, "color": "azul", "emite_alerta": False,
         "notificar": {"roles": [], "funcionarios": []}},
        {"id": 4, "nombre": "Óptimo", "desde": 95, "color": "verde", "emite_alerta": False,
         "notificar": {"roles": [], "funcionarios": []}},
    ],
}

# --------------------------------------------------------------------


def pagina_configuracion(request):
    # TODO(backend): cargar la configuración guardada (ConfigGeneral, Estado, roles, funcionarios).
    contexto = {
        "page_title": "Configuración de alertas",
        "volver_url": reverse("alertas"),
        "volver_label": "alertas",
        "nav_activa": "alertas",  # resalta "Alertas" en la navbar (ver navbar-*-button.html)
        "datos_config": {"config": CONFIG_PRUEBA, "catalogo": CATALOGO_PRUEBA},
    }
    return render(request, "alertas/configuracion.html", contexto)