"""Formato para mostrar cursos, porcentajes y niveles de alerta (comandos y correo).

No depende del idioma activo: los formatos se arman explícitamente.
"""
from decimal import ROUND_HALF_UP, Decimal

# Etiquetas de los dos niveles de gravedad de nivel_alerta para mostrar en el correo.
ETIQUETAS_NIVEL = {"critico": "Crítico", "atencion": "Atención"}


def etiqueta_curso(curso):
    """La etiqueta del curso que muestra monitoreo: nivel en romano, "°" y grupo ("I°A").

    Si el nivel no tiene romano (fuera de 1 a 4), usa el número, como Curso.nivel_romano.
    """
    return f"{curso.nivel_romano}°{curso.grupo}"


def formatear_porcentaje(valor):
    """Un decimal con coma y " %" ("40,5 %"); "sin datos" si es None.

    Redondea la mitad hacia arriba (40,05 -> 40,1), sin errores de coma flotante.
    """
    if valor is None:
        return "sin datos"
    redondeado = Decimal(str(valor)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{redondeado} %".replace(".", ",")


def formatear_porcentaje_corto(valor):
    """Como formatear_porcentaje, pero compacto: "72%", "72,5%"; "sin datos" si es None.

    Quita el ",0" de los enteros y el espacio antes del "%" (para tarjetas y campana).
    """
    return formatear_porcentaje(valor).replace(",0 %", "%").replace(" %", "%")


def formatear_revision(revisada_por="", fecha=None):
    """Quién y cuándo se revisó una alerta: "Revisada por Ana el 20/12/2026".

    Omite lo que no se sabe: sin nombre, "Revisada el 20/12/2026"; sin fecha,
    "Revisada por Ana"; sin ninguno de los dos, "Revisada". `fecha` es una date.
    """
    texto = "Revisada"
    if revisada_por:
        texto += f" por {revisada_por}"
    if fecha:
        texto += f" el {fecha.strftime('%d/%m/%Y')}"
    return texto


def formatear_nivel(nivel):
    """Etiqueta de un nivel de nivel_alerta ("critico" o "atencion")."""
    return ETIQUETAS_NIVEL[nivel]
