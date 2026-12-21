from django.db.models import Min

from alertas.models import Estado


def umbral_critico():
    """Umbral mínimo del catálogo de estados no ideales (None si no hay ninguno).

    Debe calcularse desde el catálogo completo de Estado, no desde los alumnos
    presentes: si solo hubiera alumnos en un estado intermedio, se
    etiquetarían como críticos por error.
    """
    return Estado.objects.filter(es_no_ideal=True).aggregate(
        minimo=Min("umbral_minimo")
    )["minimo"]


def nivel_alerta(estado, umbral_critico):
    """Clasifica un Estado en 'critico' o 'atencion' por orden de umbral.

    'critico' es el estado no ideal con el menor umbral_minimo del catálogo
    (si es el único no ideal, también es 'critico'); los demás son 'atencion'.
    Debe llamarse con estados que tienen es_no_ideal=True, o con el de una alerta
    que sigue vigente aunque su estado ya no emita alerta (ver
    alertas_por_curso, que ajusta el umbral para ese caso). Si umbral_critico es
    None (no hay estados no ideales) devuelve 'atencion'.
    """
    if umbral_critico is not None and estado.umbral_minimo <= umbral_critico:
        return "critico"
    return "atencion"


def clasificar_asistencia(porcentaje, estados):
    """Estado que le corresponde a `porcentaje`: el de mayor umbral_minimo que no lo supera.

    Si el porcentaje queda bajo todos los umbrales devuelve el de menor umbral, y sin estados devuelve None.
    `estados` puede venir en cualquier orden. Vive aquí (y no en asistencia) porque la usan tanto el registro de
    asistencia como la reclasificación de alumnos al cambiar los niveles (alertas no puede importar de asistencia).
    """
    estados = sorted(estados, key=lambda e: e.umbral_minimo, reverse=True)
    return next(
        (
            estado
            for estado in estados
            if porcentaje >= estado.umbral_minimo
        ),
        estados[-1] if estados else None,
    )
