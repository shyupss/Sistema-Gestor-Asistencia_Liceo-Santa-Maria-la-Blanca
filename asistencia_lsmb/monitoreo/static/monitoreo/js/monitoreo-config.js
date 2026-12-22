/*
    Configuración global de /monitoreo.
    Todo parámetro o umbral que se pueda querer ajustar sin tocar templates HTML vive aquí.
*/

// Niveles de asistencia configurados en /alertas/configuracion (los entrega la vista).
// El color de cada uno es el nombre de una familia de la paleta (ej. 'violeta').
const UMBRALES_ASISTENCIA = JSON.parse(document.getElementById('datos-niveles-asistencia')?.textContent || '[]')
    .map(({ nombre, desde, color }) => (PALETA[color]
        ? { etiqueta: nombre, desde, hex: PALETA[color], fondo: `bg-${color}-fondo`, texto: `text-${color}-oscuro` }
        : { etiqueta: nombre, desde, hex: PALETA.grisTexto, fondo: 'bg-gris-claro', texto: 'text-gris-texto' }))
    .sort((a, b) => b.desde - a.desde);

// Hay datos, pero no hay niveles configurados con qué clasificarlos
const NIVEL_SIN_UMBRALES = {
    etiqueta: '',
    hex: PALETA.azul,
    fondo: 'bg-gris-ultraclaro',
    texto: 'text-negro-texto',
};

// Estado visual cuando no hay datos que clasificar (curso sin registros)
const NIVEL_SIN_DATOS = {
    etiqueta: 'Sin registros',
    hex: PALETA.grisClaro,
    fondo: 'bg-gris-ultraclaro',
    texto: 'text-gris-texto',
};

// Ancho mínimo en pixeles que ocupa cada punto de un gráfico que tiene scroll horizontal
const GRAFICOS_SCROLL = {
    barrasMes: 56,    // Evolución de asistencia (vista mensual)
    barrasDia: 36,    // Evolución de asistencia (vista diaria)
    barrasCurso: 56,  // Porcentaje de alertas por curso
    lineaMes: 64,     // Tendencia de alertas activas
};

// Devuelve el objeto de UMBRALES_ASISTENCIA que corresponde a un porcentaje
function nivelAsistencia(porcentaje) {
    if (porcentaje === null || porcentaje === undefined || porcentaje === '') return NIVEL_SIN_DATOS;
    const valor = Number(porcentaje);
    if (Number.isNaN(valor)) return NIVEL_SIN_DATOS;

    return UMBRALES_ASISTENCIA.find((nivel) => valor >= nivel.desde)
        ?? UMBRALES_ASISTENCIA[UMBRALES_ASISTENCIA.length - 1]
        ?? NIVEL_SIN_UMBRALES;
}

// Pinta cada tarjeta [data-nivel-asistencia="<porcentaje>"] con el color de su nivel
function aplicarNivelesAsistencia(raiz = document) {
    raiz.querySelectorAll('[data-nivel-asistencia]').forEach((el) => {
        const nivel = nivelAsistencia(el.dataset.nivelAsistencia);
        el.classList.add(nivel.fondo);
        el.querySelectorAll('[data-nivel-texto]').forEach((texto) => texto.classList.add(nivel.texto));
        el.title = nivel.etiqueta;
    });
}

// Dibuja la leyenda de umbrales dentro de cada [data-leyenda-asistencia].
// Hasta 4 niveles quedan a la vista; con más, se despliegan desde el botón "Niveles".
function renderLeyendaAsistencia(raiz = document) {
    const niveles = UMBRALES_ASISTENCIA;

    const crear = (etiqueta, clases, ...hijos) => {
        const el = document.createElement(etiqueta);
        el.className = clases;
        el.append(...hijos);
        return el;
    };
    const punto = (nivel, tamano) => {
        const el = crear('span', `${tamano} shrink-0 rounded-full`);
        el.style.backgroundColor = nivel.hex;
        return el;
    };
    const rango = (nivel, i) => {
        const mayor = niveles[i - 1];
        if (i === 0) return `≥ ${nivel.desde}%`;
        if (i === niveles.length - 1) return `< ${mayor.desde}%`;
        return `${nivel.desde}-${mayor.desde - 1}%`;
    };

    const enLinea = () => niveles.map((nivel, i) => crear('span',
        'inline-flex items-center gap-1.5 whitespace-nowrap text-xs text-gris-texto',
        punto(nivel, 'h-2.5 w-2.5'), `${nivel.etiqueta} ${rango(nivel, i)}`));

    const desplegable = (contenedor) => {
        const puntos = crear('span', 'inline-flex gap-0.5', ...niveles.map((nivel) => punto(nivel, 'h-1.5 w-1.5')));
        puntos.setAttribute('aria-hidden', 'true');

        const boton = crear('summary', 'inline-flex cursor-pointer list-none items-center gap-1.5 rounded-full border '
            + 'border-azul-suave bg-azul-claro px-2.5 py-1 text-xs font-medium text-azul transition-colors '
            + 'hover:bg-azul-fondo [&::-webkit-details-marker]:hidden', puntos, 'Niveles');

        const lista = crear('ul', 'absolute right-0 top-full z-20 mt-1 w-64 max-w-full space-y-1.5 rounded-lg border '
            + 'border-azul-contraste bg-blanco-tarjeta p-3 shadow-lg', ...niveles.map((nivel, i) => crear('li',
            'flex items-center gap-2 text-xs',
            punto(nivel, 'h-2.5 w-2.5'),
            crear('span', 'min-w-0 flex-1 truncate text-negro-texto', nivel.etiqueta),
            crear('span', 'shrink-0 text-gris-texto', rango(nivel, i)))));

        const detalle = crear('details', '', boton, lista);

        // Se cierra con un clic fuera o con Esc
        document.addEventListener('click', (e) => {
            if (!detalle.contains(e.target)) detalle.open = false;
        });
        document.addEventListener('keydown', (e) => {
            if (e.key !== 'Escape' || !detalle.open) return;
            detalle.open = false;
            boton.focus();
        });

        // La lista se alinea con el borde derecho de la cabecera, aunque el botón baje de línea
        contenedor.parentElement.classList.add('relative');
        contenedor.classList.add('ml-auto');

        return detalle;
    };

    raiz.querySelectorAll('[data-leyenda-asistencia]').forEach((contenedor) => {
        if (!niveles.length) {
            contenedor.replaceChildren(crear('span', 'text-xs text-gris-texto', 'Sin umbrales configurados'));
        } else if (niveles.length <= 4) {
            contenedor.replaceChildren(...enLinea());
        } else {
            contenedor.replaceChildren(desplegable(contenedor));
        }
    });
}