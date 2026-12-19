FERIADOS_IRRENUNCIABLES = {
    (1, 1),
    (5, 1),
    (9, 18),
    (9, 19),
    (12, 25),
}


class FeriadosError(RuntimeError):
    """Error al intentar registrar asistencia en un feriado irrenunciable."""


def validar_dia_asistencia(fecha):
    if (fecha.month, fecha.day) in FERIADOS_IRRENUNCIABLES:
        raise FeriadosError(
            f"El {fecha.strftime('%d/%m/%Y')} es feriado irrenunciable y no "
            "corresponde registrar asistencia."
        )
