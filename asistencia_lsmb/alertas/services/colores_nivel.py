FAMILIAS_CON_TONOS = frozenset({'rojo', 'amarillo', 'verde', 'azul', 'violeta', 'naranja', 'turquesa', 'rosa'})


def clases_pastilla(color):
    if color in FAMILIAS_CON_TONOS:
        return {
            'fondo': f'bg-{color}-fondo',
            'texto': f'text-{color}-oscuro',
            'borde': f'border-{color}',
            'cuenta': f'bg-{color}-contraste/60',
            'punto': f'bg-{color}',
        }
    return {
        'fondo': 'bg-gris-claro',
        'texto': 'text-negro-texto',
        'borde': 'border-gris-texto',
        'cuenta': 'bg-gris-iconos/40',
        'punto': 'bg-gris-iconos',
    }