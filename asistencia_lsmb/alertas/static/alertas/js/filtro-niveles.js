/*
 * Filtro por nivel del listado de alertas: componente Alpine `filtroNiveles` (template filtro-niveles.html).
 *
 * SELECCIÓN. Una pastilla por nivel que emite alerta; selección múltiple. Sin ninguna activa se muestran todos los
 * niveles. Cada vez que cambia la selección se envía #filtro-form (GET) con un campo `nivel` por cada nivel activo, así
 * curso, rango, orden y por página conservan la selección y `page` se reinicia (no es campo del form). Las pastillas se
 * pintan en el servidor con su estado; aquí solo se mantiene la selección y se envía el form.
 *
 * DISTRIBUCIÓN. Las pastillas van en una sola línea: se muestran las que caben y el resto queda tras el botón "+N".
 * Una pastilla activa nunca se oculta antes que una inactiva; si ni así caben todas las activas, el "+N" se resalta y
 * muestra cuántas activas quedaron ocultas. Se mide el ancho real de cada pastilla, así que se recalcula al cargar, al
 * cambiar el ancho del contenedor o de una pastilla (estilos o tipografía que llegan tarde) y al cargar las fuentes.
 * Las pastillas ocultas usan display:none (no reciben foco). Es DOM directo, no Alpine: hay que medir y decidir en el
 * mismo instante, sin esperar a que Alpine actualice la vista.
 *
 * MENÚ DEL "+N" (components/base/menu-niveles.html). Lista todos los niveles con una casilla. Desktop: burbuja junto al
 * botón, con una flecha que le apunta. Mobile: hoja inferior con fondo oscuro. A diferencia de las pastillas, las
 * casillas no aplican al instante (cada cambio recargaría la página): editan un borrador y "Aplicar" lo envía en una
 * sola recarga. Esc, la X o tocar fuera cierran sin aplicar. Es modal: el foco queda dentro y vuelve al "+N" al cerrar.
 * La mecánica (posición, foco, scroll) es la del menú de configuración (configuracion.js, sección "Menús").
 *
 * FOCO TRAS LA RECARGA. Marcar una pastilla o aplicar el menú recarga la página y el foco se perdería. Si el foco estaba
 * visible (se usó el teclado), antes de enviar se guarda en sessionStorage dónde estaba (una pastilla, el "+N" o
 * "Limpiar") y la página nueva lo devuelve al elemento equivalente: la misma pastilla; si ya no se ve, el "+N"; y si
 * tampoco, la primera pastilla. Con el mouse no se guarda nada: no hay que mostrar un anillo de foco que nadie pidió.
 *
 * BOTÓN "ATRÁS". El navegador puede restaurar la página tal como quedó al salir (caché de ida y vuelta), con la pastilla
 * ya cambiada pero con el listado anterior. En ese caso (pageshow con persisted) se vuelve a la selección con la que el
 * servidor pintó esa página.
 */
(() => {
    // Separación entre los elementos de la fila (px): el gap-x-1.5 de filtro-niveles.html
    const SEPARACION = 6;

    // Aspecto del "+N": normal, o resaltado cuando oculta alguna pastilla activa
    const MAS_NORMAL = ['bg-gris-ultraclaro', 'text-gris-texto', 'border-transparent', 'hover:bg-gris-claro'];
    const MAS_RESALTADO = ['bg-azul-claro', 'text-azul-oscuro', 'border-azul', 'hover:bg-azul-fondo'];

    // Burbuja (desktop)
    const MENU_MARGEN = 12; // px mínimos entre la burbuja y el borde de la ventana
    const MENU_SEPARACION = 12; // px entre el "+N" y la burbuja (incluye la flecha)
    const MENU_ALTO_MIN = 160; // px: la burbuja nunca se achica más que esto aunque haya poco espacio (su lista hace scroll)
    const MENU_DESFASE_FLECHA = 52; // px entre el borde izquierdo de la burbuja y su flecha cuando hay espacio

    // Foco tras la recarga
    const CLAVE_FOCO = 'filtroNiveles:foco';
    const VIGENCIA_GUARDADO = 10000; // ms: un foco guardado más viejo que esto es de otra visita y se ignora
    const VIGENCIA_FOCO = 2000; // ms durante los que se sigue intentando devolver el foco (los estilos pueden llegar tarde)

    const SELECTOR_ENFOCABLE = 'button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';
    // Controles visibles dentro de `raiz` (offsetParent null = oculto con display:none)
    const enfocables = (raiz) => [...raiz.querySelectorAll(SELECTOR_ENFOCABLE)].filter((el) => el.offsetParent !== null);

    // Lado de la burbuja: debajo del botón si cabe; si no, encima; si no cabe en ninguno, en el de más espacio
    // (la lista hace scroll dentro de ese espacio).
    const elegirLado = (alto, espacioAbajo, espacioArriba) => {
        if (alto <= espacioAbajo) return 'abajo';
        if (alto <= espacioArriba) return 'arriba';
        return espacioAbajo >= espacioArriba ? 'abajo' : 'arriba';
    };

    /**
     * Decide qué pastillas caben en una línea.
     *
     * anchos       ancho (px) de cada pastilla, de la más a la menos grave
     * activas      booleano por pastilla: si está activa
     * disponible   ancho útil de la fila (px)
     * anchoMas     ancho del botón "+N" (px)
     * anchoLimpiar ancho del botón "Limpiar" (px); 0 si no se ve
     * Devuelve un booleano por pastilla (true = visible). Las visibles conservan el orden de gravedad.
     */
    function elegirVisibles(anchos, activas, disponible, anchoMas, anchoLimpiar) {
        const extraLimpiar = anchoLimpiar > 0 ? anchoLimpiar + SEPARACION : 0;
        const todas = anchos.reduce((suma, ancho) => suma + ancho, 0) + SEPARACION * Math.max(anchos.length - 1, 0);
        if (todas + extraLimpiar <= disponible) return anchos.map(() => true);

        // No caben todas: se reserva el "+N". Cada pastilla que se suma ocupa su ancho más la separación que la
        // aparta de la siguiente (o del "+N"). Primero las activas, luego las inactivas, cada grupo en orden de
        // gravedad; se corta en la primera que no cabe para no saltarse niveles dentro de un grupo.
        let usado = anchoMas + extraLimpiar;
        const visibles = anchos.map(() => false);
        const indices = [...anchos.keys()];
        const prioridad = [...indices.filter((i) => activas[i]), ...indices.filter((i) => !activas[i])];
        for (const i of prioridad) {
            if (usado + anchos[i] + SEPARACION > disponible) break;
            usado += anchos[i] + SEPARACION;
            visibles[i] = true;
        }
        return visibles;
    }

    // Expuesto para pruebas
    window.FiltroNiveles = { elegirVisibles };

    const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;

    document.addEventListener('alpine:init', () => {
        Alpine.data('filtroNiveles', (activos = []) => {
            // Botón "+N" que abrió el menú. Va fuera del estado para no guardar un elemento del DOM en el proxy reactivo.
            let anclaMenu = null;
            // Foco que hay que devolver tras la recarga ({ tipo: 'nivel' | 'mas' | 'limpiar', id }), mientras dure el intento
            let focoPendiente = null;
            // Ids de los niveles activos que pintó el servidor (vacío = todos los niveles). Los valida la vista: aquí solo
            // se normalizan.
            const inicial = activos.map(Number).filter(Number.isInteger);

            return {
                seleccion: [...inicial],

                esActivo(id) {
                    return this.seleccion.includes(id);
                },

                alternar(id) {
                    this.seleccion = this.esActivo(id) ? this.seleccion.filter((n) => n !== id) : [...this.seleccion, id];
                    this.aplicar();
                },

                limpiar() {
                    this.seleccion = [];
                    this.aplicar();
                },

                // Los inputs ocultos (uno por id de `seleccion`) se actualizan en el siguiente tick: el form se envía después.
                // El foco se guarda ya, mientras el elemento que lo tiene sigue en pantalla (el menú se cierra en este tick).
                aplicar() {
                    this.guardarFoco();
                    this.$nextTick(() => {
                        const form = document.getElementById('filtro-form');
                        if (form) form.submit();
                    });
                },

                init() {
                    this.prepararFoco();
                    // "Atrás" con la página restaurada tal como quedó: se vuelve a la selección que pintó el servidor
                    window.addEventListener('pageshow', (evento) => {
                        if (!evento.persisted) return;
                        this.cerrarMenu(false);
                        this.seleccion = [...inicial];
                        this.distribuir();
                    });
                    // Tras el siguiente tick Alpine ya aplicó x-show (por ejemplo, el de "Limpiar")
                    this.$nextTick(() => {
                        this.distribuir();
                        if (!('ResizeObserver' in window)) return;
                        // También se observan las pastillas: si los estilos o la tipografía llegan después de la primera
                        // medición, su ancho cambia aunque el del contenedor no.
                        const observador = new ResizeObserver(() => this.distribuir());
                        observador.observe(this.$el);
                        this.$el.querySelectorAll('[data-nivel-id]').forEach((pastilla) => observador.observe(pastilla));
                    });
                    if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => this.distribuir());
                },

                // ---------- Distribución

                // Muestra las pastillas que caben en la línea y deja el resto tras el "+N".
                distribuir() {
                    const raiz = this.$el;
                    const pastillas = [...raiz.querySelectorAll('[data-nivel-id]')];
                    const mas = raiz.querySelector('[data-mas]');
                    if (!pastillas.length || !mas) return;
                    try {
                        const estilo = getComputedStyle(raiz);
                        const disponible = Math.floor(
                            raiz.clientWidth - parseFloat(estilo.paddingLeft) - parseFloat(estilo.paddingRight)
                        );
                        // Sin layout (contenedor oculto): no hay nada que medir; se recalcula cuando aparezca
                        if (!(disponible > 0)) return;

                        const activas = pastillas.map((p) => this.esActivo(Number(p.dataset.nivelId)));

                        // Se mide con todo a la vista y el "+N" en su versión más ancha. Todo ocurre en el mismo
                        // instante (sin pintar entre medio), así que no hay parpadeo.
                        pastillas.forEach((p) => { p.style.display = ''; });
                        this.pintarMas(mas, pastillas.length, activas.filter(Boolean).length);
                        mas.style.display = '';
                        const limpiar = raiz.querySelector('[data-limpiar]');
                        const anchoLimpiar = limpiar && getComputedStyle(limpiar).display !== 'none' ? limpiar.offsetWidth + 1 : 0;
                        // offsetWidth es entero y no cuenta transformaciones (hover:scale-105): se suma 1 px por elemento
                        const anchos = pastillas.map((p) => p.offsetWidth + 1);

                        const visibles = elegirVisibles(anchos, activas, disponible, mas.offsetWidth + 1, anchoLimpiar);
                        pastillas.forEach((p, i) => { p.style.display = visibles[i] ? '' : 'none'; });

                        const ocultas = visibles.filter((v) => !v).length;
                        this.pintarMas(mas, ocultas, activas.filter((a, i) => a && !visibles[i]).length);
                        mas.style.display = ocultas ? '' : 'none';
                        // Sin "+N" no hay de dónde colgar el menú: si estaba abierto se cierra (sin devolver el foco)
                        if (!ocultas) this.cerrarMenu(false);
                        else this.reubicarSiAbierto();
                    } catch (error) {
                        // Si algo falla se vuelve a mostrar todo, con salto de línea
                        console.error('[filtro-niveles] no se pudo distribuir las pastillas:', error);
                        pastillas.forEach((p) => { p.style.display = ''; });
                        mas.style.display = 'none';
                        this.cerrarMenu(false);
                        raiz.classList.remove('flex-nowrap', 'overflow-hidden');
                        raiz.classList.add('flex-wrap', 'gap-y-3');
                    }
                    this.restaurarFoco();
                },

                // ---------- Foco tras la recarga

                // Guarda dónde está el foco si se ve (teclado). Sin sessionStorage o sin :focus-visible no se guarda nada.
                guardarFoco() {
                    try {
                        const actual = document.activeElement;
                        let foco = null;
                        if (actual && actual.matches(':focus-visible')) {
                            if (actual.dataset.nivelId) foco = { tipo: 'nivel', id: Number(actual.dataset.nivelId) };
                            else if (actual.hasAttribute('data-limpiar')) foco = { tipo: 'limpiar' };
                            else if (this.$refs.panelMenu && this.$refs.panelMenu.contains(actual)) foco = { tipo: 'mas' };
                        }
                        if (foco) sessionStorage.setItem(CLAVE_FOCO, JSON.stringify({ ...foco, hora: Date.now() }));
                        else sessionStorage.removeItem(CLAVE_FOCO);
                    } catch (error) {
                        // Sin sessionStorage (bloqueado) o sin :focus-visible (navegador antiguo): no se devuelve el foco
                    }
                },

                // Lee (y borra) el foco guardado antes de la recarga y deja pendiente devolverlo. Se deja de intentar apenas
                // el usuario actúa (tecla o toque) o pasado un rato.
                prepararFoco() {
                    let foco = null;
                    try {
                        const guardado = sessionStorage.getItem(CLAVE_FOCO);
                        if (guardado === null) return;
                        sessionStorage.removeItem(CLAVE_FOCO); // se borra antes de leerlo: uno dañado tampoco queda guardado
                        foco = JSON.parse(guardado);
                    } catch (error) {
                        return;
                    }
                    if (!foco || !['nivel', 'mas', 'limpiar'].includes(foco.tipo) || !(Date.now() - foco.hora < VIGENCIA_GUARDADO)) return;
                    focoPendiente = foco;
                    const eventos = ['keydown', 'pointerdown'];
                    const soltar = () => {
                        focoPendiente = null;
                        clearTimeout(plazo);
                        eventos.forEach((tipo) => document.removeEventListener(tipo, soltar, true));
                    };
                    const plazo = setTimeout(soltar, VIGENCIA_FOCO);
                    eventos.forEach((tipo) => document.addEventListener(tipo, soltar, true));
                },

                // Devuelve el foco al elemento equivalente. Se llama tras cada distribución mientras haya un foco pendiente:
                // si los estilos llegaron tarde y la pastilla enfocada pasó a estar oculta, el foco cae al <body> y se
                // reubica. Si el foco ya está en otro elemento (el usuario se movió), no se toca.
                restaurarFoco() {
                    if (!focoPendiente) return;
                    const actual = document.activeElement;
                    if (actual && actual !== document.body && actual !== document.documentElement) return;
                    const raiz = this.$el;
                    const visible = (el) => el && el.offsetParent !== null;
                    const pastillas = [...raiz.querySelectorAll('[data-nivel-id]')].filter(visible);
                    const mas = raiz.querySelector('[data-mas]');
                    const masVisible = visible(mas) ? mas : null;
                    let destino = null;
                    if (focoPendiente.tipo === 'nivel') destino = pastillas.find((p) => Number(p.dataset.nivelId) === focoPendiente.id) || masVisible;
                    else if (focoPendiente.tipo === 'mas') destino = masVisible;
                    destino = destino || pastillas[0];
                    if (destino) destino.focus();
                },

                // Texto, insignia, aspecto y nombre accesible del "+N": `ocultas` niveles, `activasOcultas` de ellos activos.
                pintarMas(mas, ocultas, activasOcultas) {
                    mas.querySelector('[data-mas-n]').textContent = `+${ocultas}`;
                    const insignia = mas.querySelector('[data-mas-activas]');
                    insignia.style.display = activasOcultas ? '' : 'none';
                    insignia.querySelector('[data-mas-activas-n]').textContent = activasOcultas;

                    MAS_NORMAL.forEach((c) => mas.classList.toggle(c, !activasOcultas));
                    MAS_RESALTADO.forEach((c) => mas.classList.toggle(c, activasOcultas > 0));

                    let etiqueta = plural(ocultas, 'nivel más', 'niveles más');
                    if (activasOcultas) etiqueta += ` (${plural(activasOcultas, 'seleccionado', 'seleccionados')})`;
                    mas.title = etiqueta;
                    mas.setAttribute('aria-label', `Mostrar ${etiqueta}`);
                },

                // ---------- Menú del "+N"
                menu: { abierto: false, lado: 'abajo' },
                // Niveles marcados en el menú: parte de la selección actual y solo se aplica con "Aplicar"
                borrador: [],

                get textoSeleccionados() {
                    const n = this.borrador.length;
                    return n ? plural(n, 'seleccionado', 'seleccionados') : 'Todos los niveles';
                },

                abrirMenu(ancla) {
                    anclaMenu = ancla;
                    this.borrador = [...this.seleccion];
                    this.menu = { abierto: true, lado: 'abajo' };
                    this.bloquearScroll(true);
                    this.$nextTick(() => { this.reubicarMenu(); this.enfocarMenu(); });
                },

                // `devolverFoco`: false cuando el cierre no viene del usuario (se recarga la página o desaparece el "+N")
                cerrarMenu(devolverFoco = true) {
                    if (!this.menu.abierto) return;
                    this.menu.abierto = false;
                    this.bloquearScroll(false);
                    const ancla = anclaMenu;
                    anclaMenu = null;
                    if (devolverFoco && ancla && ancla.isConnected && ancla.offsetParent !== null) ancla.focus();
                },

                alternarBorrador(id) {
                    this.borrador = this.borrador.includes(id) ? this.borrador.filter((n) => n !== id) : [...this.borrador, id];
                },

                // Desmarca todas las casillas; no recarga hasta "Aplicar"
                limpiarBorrador() {
                    this.borrador = [];
                },

                // Una sola recarga con lo marcado. Si no cambió nada, solo se cierra (sin recargar).
                aplicarMenu() {
                    const igual = this.borrador.length === this.seleccion.length
                        && this.borrador.every((id) => this.seleccion.includes(id));
                    if (igual) {
                        this.cerrarMenu();
                        return;
                    }
                    this.seleccion = [...this.borrador];
                    this.cerrarMenu(false);
                    this.aplicar();
                },

                // En mobile la hoja bloquea el scroll de la página; en desktop la burbuja sigue al botón al hacer scroll
                bloquearScroll(activo) {
                    const mobile = !window.matchMedia('(min-width: 1024px)').matches;
                    document.body.classList.toggle('overflow-hidden', activo && mobile);
                },

                // Ubica la burbuja (desktop) junto al "+N", con la flecha apuntándole: debajo si cabe; si no, encima; si no
                // cabe en ninguno de los dos lados, en el de más espacio con la lista haciendo scroll. Es `position:
                // fixed`: las coordenadas son de la ventana y se escriben directo en el elemento. En mobile no se usa: la
                // hoja va fija abajo y se limpian los estilos de desktop.
                // `conservarLado`: al hacer scroll o al moverse el botón solo se siguen las coordenadas, sin volver a
                // elegir el lado (para que la burbuja no salte de arriba a abajo mientras se desplaza la página).
                reubicarMenu(conservarLado = false) {
                    const panel = this.$refs.panelMenu;
                    if (!this.menu.abierto || !panel || !anclaMenu) return;
                    if (!anclaMenu.isConnected || anclaMenu.offsetParent === null) { this.cerrarMenu(false); return; }
                    if (!conservarLado) this.bloquearScroll(true);
                    const estilo = panel.style;
                    if (!window.matchMedia('(min-width: 1024px)').matches) {
                        ['top', 'bottom', 'left', 'max-height', 'transform-origin'].forEach((p) => estilo.removeProperty(p));
                        return;
                    }
                    const ancla = anclaMenu.getBoundingClientRect();
                    const ventana = document.documentElement;
                    const espacioAbajo = ventana.clientHeight - ancla.bottom - MENU_SEPARACION - MENU_MARGEN;
                    const espacioArriba = ancla.top - MENU_SEPARACION - MENU_MARGEN;

                    let lado = this.menu.lado;
                    if (!conservarLado) {
                        estilo.setProperty('max-height', 'none'); // se mide la altura natural, sin tope
                        lado = elegirLado(panel.offsetHeight, espacioAbajo, espacioArriba);
                        if (lado !== this.menu.lado) this.menu.lado = lado;
                    }
                    const abajo = lado === 'abajo';
                    estilo.setProperty('max-height', `${Math.max(MENU_ALTO_MIN, Math.floor(abajo ? espacioAbajo : espacioArriba))}px`);

                    // Horizontal: la flecha cae sobre el centro del botón; si no hay espacio, se corre la burbuja y la flecha
                    // sigue apuntando al botón (sin llegar a las esquinas redondeadas)
                    const ancho = panel.offsetWidth;
                    const centro = ancla.left + ancla.width / 2;
                    const maxIzquierda = Math.max(MENU_MARGEN, ventana.clientWidth - ancho - MENU_MARGEN);
                    const izquierda = Math.min(Math.max(centro - MENU_DESFASE_FLECHA, MENU_MARGEN), maxIzquierda);
                    const flecha = Math.min(Math.max(centro - izquierda, 20), Math.max(20, ancho - 20));
                    estilo.setProperty('left', `${Math.round(izquierda)}px`);
                    estilo.setProperty('--menu-flecha', `${Math.round(flecha)}px`);
                    // Vertical: abajo se fija el borde superior bajo el botón; arriba, el inferior sobre el botón
                    if (abajo) {
                        estilo.setProperty('top', `${Math.round(ancla.bottom + MENU_SEPARACION)}px`);
                        estilo.setProperty('bottom', 'auto');
                    } else {
                        estilo.setProperty('top', 'auto');
                        estilo.setProperty('bottom', `${Math.round(ventana.clientHeight - ancla.top + MENU_SEPARACION)}px`);
                    }
                    // La animación de entrada crece desde la flecha
                    estilo.setProperty('transform-origin', `${Math.round(flecha)}px ${abajo ? '0' : '100%'}`);
                },

                reubicarSiAbierto() {
                    if (this.menu.abierto) this.$nextTick(() => this.reubicarMenu(true));
                },

                // Al abrir, el foco va a la primera casilla (no a la X)
                enfocarMenu() {
                    const panel = this.$refs.panelMenu;
                    if (!panel) return;
                    const cuerpo = panel.querySelector('[data-cuerpo-menu]');
                    const destino = (cuerpo && enfocables(cuerpo)[0]) || enfocables(panel)[0];
                    if (destino) destino.focus();
                },

                // Tab y Shift+Tab dan la vuelta dentro del menú (es modal: el resto de la página queda detrás)
                atraparFoco(evento) {
                    const panel = this.$refs.panelMenu;
                    if (!panel) return;
                    const lista = enfocables(panel);
                    if (!lista.length) return;
                    const primero = lista[0];
                    const ultimo = lista[lista.length - 1];
                    if (evento.shiftKey && document.activeElement === primero) {
                        evento.preventDefault();
                        ultimo.focus();
                    } else if (!evento.shiftKey && document.activeElement === ultimo) {
                        evento.preventDefault();
                        primero.focus();
                    }
                },
            };
        });
    });
})();