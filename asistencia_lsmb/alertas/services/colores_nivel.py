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


def clases_tarjeta(color):
    """Clases de Tailwind de la tarjeta del listado para un Estado.color.

    Las familias con tonos usan el borde, el fondo claro, el ícono y la insignia de su
    color. `gris` y cualquier valor desconocido usan un gris legible: la paleta no
    tiene los tonos DEFAULT, fondo ni oscuro de gris, y sin esto la tarjeta saldría sin
    borde ni fondo en la insignia.
    """
    if color in FAMILIAS_CON_TONOS:
        return {
            'borde': f'border-l-{color}',
            'icono_fondo': f'bg-{color}-claro',
            'icono': f'text-{color}',
            'insignia_fondo': f'bg-{color}-fondo',
            'insignia_texto': f'text-{color}-oscuro',
        }
    return {
        'borde': 'border-l-gris-texto',
        'icono_fondo': 'bg-gris-claro',
        'icono': 'text-gris-texto',
        'insignia_fondo': 'bg-gris-claro',
        'insignia_texto': 'text-negro-texto',
    }


# Los mismos tonos de la paleta de static/js/tailwind.config.js, en hexadecimal: los clientes de
# correo no cargan Tailwind, así que el correo los lleva en línea. Un test los compara con el
# archivo de la paleta. borde = DEFAULT, fondo = fondo, texto = oscuro, claro = claro.
TONOS_CORREO = {
    'azul': {'borde': '#1B5FA8', 'fondo': '#D4EAFF', 'texto': '#0F3A66', 'claro': '#EAF4FC'},
    'verde': {'borde': '#2F9E58', 'fondo': '#DEFFEA', 'texto': '#1A6035', 'claro': '#EDFAF3'},
    'amarillo': {'borde': '#E3A72E', 'fondo': '#FFF2D8', 'texto': '#7A540F', 'claro': '#FEF7E8'},
    'rojo': {'borde': '#D9453D', 'fondo': '#FFDCDA', 'texto': '#791F1F', 'claro': '#FCEBEB'},
    'violeta': {'borde': '#7C3AED', 'fondo': '#F0E6FF', 'texto': '#4C1D75', 'claro': '#F8F4FF'},
    'naranja': {'borde': '#C45116', 'fondo': '#FCE8DC', 'texto': '#78350F', 'claro': '#FFF6F0'},
    'turquesa': {'borde': '#0F8B83', 'fondo': '#D9F5F1', 'texto': '#115E59', 'claro': '#EFFAF8'},
    'rosa': {'borde': '#D9468B', 'fondo': '#FCE1ED', 'texto': '#831843', 'claro': '#FFF4F8'},
}
# Gris (y cualquier color desconocido): como clases_pastilla, un gris legible.
TONOS_CORREO_GRIS = {'borde': '#6B7280', 'fondo': '#E5E7EB', 'texto': '#1F2937', 'claro': '#F3F4F6'}


def tonos_correo(color):
    """Tonos (borde, fondo, texto, claro) en hexadecimal de un Estado.color, para el correo."""
    return TONOS_CORREO.get(color, TONOS_CORREO_GRIS)