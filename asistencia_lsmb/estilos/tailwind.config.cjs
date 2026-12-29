// Compila los estilos con la MISMA paleta que usa el navegador en desarrollo (static/js/tailwind.config.js).
const path = require('path');

global.tailwind = {};
require('../static/js/tailwind.config.js');

const raiz = path.resolve(__dirname, '..');
const familias = Object.keys(global.tailwind.config.theme.extend.colors).join('|');

module.exports = {
    ...global.tailwind.config,
    content: [
        `${raiz}/templates/**/*.html`,
        `${raiz}/*/templates/**/*.html`,
        `${raiz}/static/js/*.js`,
        `${raiz}/*/static/**/*.js`,
        // Clases escritas en Python: formularios y colores de los niveles.
        `${raiz}/*/forms*.py`,
        `${raiz}/*/services/*.py`,
        `${raiz}/*/templatetags/*.py`,
    ],
    // Clases que se arman en tiempo de ejecución, que el compilador no puede ver en el código.
    safelist: [
        { pattern: new RegExp(`^bg-(${familias})-fondo$`) },      // monitoreo-config.js
        { pattern: new RegExp(`^text-(${familias})-oscuro$`) },   // monitoreo-config.js
        { pattern: /^grid-cols-([1-9]|1[0-2])$/, variants: ['sm'] },  // tarjetas por nivel
    ],
};
