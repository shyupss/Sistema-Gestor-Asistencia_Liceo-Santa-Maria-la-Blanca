/*
    Campana de notificaciones del header — componente Alpine `campanaAlertas`.
    Lo usa alertas/templates/alertas/components/campana/campana.html (se carga con un <script> normal ANTES de que
    arranque Alpine, que va con `defer` en base.html; por eso alcanza con registrar el componente en `alpine:init`).

    Responsabilidades:
      - abrir / cerrar el panel (botón, Esc, clic fuera, Tab hacia fuera);
      - foco: al abrir pasa al panel; al cerrar con Esc o con el botón vuelve a la campana;
      - nombre accesible del botón con el número de alertas sin revisar;
      - ubicar el panel bajo la campana: ancho, posición horizontal, flecha y alto máximo;
      - ajustar la lista a una ventana de exactamente 5 filas (el resto, con scroll);
      - alertas nuevas: `esNueva(id)` pinta el punto azul y el semibold; al cerrar el panel el badge desaparece y las
        alertas quedan como "vistas" (la próxima vez ya no tienen punto azul);
      - avisar al servidor que se vieron (POST a `urlVistas`, con `corte` = instante en que se armó la página). Sin
        `urlVistas` (mientras el backend no la entrega) no se envía nada y todo funciona igual en la página.
*/
(() => {
    'use strict';

    // Medidas del wireframe (Figma, desktop 1280 px y mobile 430 px)
    const ANCHO_MAX = 400;            // ancho del panel en desktop
    const MARGEN = 15;                // distancia mínima a los bordes de la ventana (en mobile: los 15 px del wireframe)
    const DESFASE_FLECHA = 250;       // en desktop la flecha cae a 250 px del borde izquierdo del panel
    const ALTO_FLECHA = 22;           // la punta de la flecha toca el borde inferior del botón
    const MARGEN_FLECHA = 24;         // la flecha no se acerca más que esto a las esquinas redondeadas
    const ALTO_MIN = 160;             // el panel nunca se encoge más que esto (si no cabe, la ventana hace scroll)
    const FILAS_VISIBLES = 5;         // la lista muestra 5 filas; si hay más (hasta 10) se hace scroll dentro de ella
    // Bajo el breakpoint `lg` (1024 px) aparece la navbar inferior (fixed, z-50): su alto (~72–76 px) más el botón "+" que
    // sobresale 28 px, más un poco de aire. El panel no debe tapar ni llegar a la navbar.
    const MQ_NAVBAR_INFERIOR = '(max-width: 1023.98px)';
    const RESERVA_NAVBAR_INFERIOR = 76 + 28 + 12;

    const entre = (valor, min, max) => Math.min(Math.max(valor, min), max);

    document.addEventListener('alpine:init', () => {
        Alpine.data('campanaAlertas', (config = {}) => {
            let cuadro = 0; // requestAnimationFrame pendiente (fuera del estado reactivo)

            return {
                abierto: false,
                // Alertas sin revisar: es el número del badge. Llega del servidor ya calculado.
                pendientes: Number(config.pendientes) || 0,
                // Ids de las alertas nuevas del panel (con punto azul). Pueden ser menos que `pendientes`: el badge
                // cuenta todas las sin revisar y el panel solo muestra las 10 más recientes.
                nuevas: Array.isArray(config.nuevas) ? config.nuevas.map(Number) : [],
                // true cuando ya se cerró el panel con novedades: la próxima apertura las muestra como vistas
                vistas: false,
                // Aviso al servidor de que las alertas se vieron (los entrega el backend; ver propuesta de la fase 5):
                //   corte     instante (ISO) en que el servidor armó esta página: solo se marca como visto lo que ya existía
                //   urlVistas endpoint POST; vacío = no se avisa
                //   csrf      token CSRF para la cabecera X-CSRFToken
                corte: String(config.corte || ''),
                urlVistas: String(config.urlVistas || ''),
                csrf: String(config.csrf || ''),

                esNueva(id) {
                    return this.nuevas.includes(id);
                },

                // Nombre accesible del botón. El badge es solo visual (aria-hidden), así que el número va aquí. Se dice el
                // número exacto (no el "99+"): un lector de pantalla puede leerlo completo.
                etiqueta() {
                    if (this.pendientes <= 0) return 'Notificaciones';
                    return `Notificaciones, ${this.pendientes} ${this.pendientes === 1 ? 'alerta sin revisar' : 'alertas sin revisar'}`;
                },

                // Al cerrar con el botón el foco se queda en él (Safari no enfoca los botones al hacer clic)
                alternar() {
                    if (this.abierto) this.cerrar(true);
                    else this.abrir();
                },

                abrir() {
                    if (this.abierto) return;
                    // Las novedades de la vez anterior ya se vieron: sin punto azul. Se limpia al abrir (y no al cerrar)
                    // para que no cambien mientras el panel se desvanece.
                    if (this.vistas) this.nuevas = [];
                    this.abierto = true;
                    // El panel se mide cuando ya está visible; la lista siempre parte desde la alerta más reciente
                    this.$nextTick(() => {
                        if (!this.abierto) return;
                        this.reubicar();
                        if (this.$refs.lista) this.$refs.lista.scrollTop = 0;
                        // El foco pasa al panel (es un diálogo): el lector de pantalla anuncia "Notificaciones" y el
                        // siguiente Tab llega a "Ir a alertas". Sin scroll: la posición ya la resolvió `reubicar`.
                        this.$refs.panel.focus({ preventScroll: true });
                    });
                },

                // `devolverFoco`: true con Esc y con el botón (el foco vuelve a la campana). Con clic fuera o al salir con Tab
                // el foco queda donde el usuario lo puso.
                cerrar(devolverFoco = false) {
                    if (!this.abierto) return;
                    this.abierto = false;
                    this.marcarVistas();
                    if (devolverFoco) this.$refs.boton.focus();
                },

                // Tab / Shift+Tab fuera de la campana: el panel es un popover (no atrapa el foco), así que se cierra en vez de
                // quedar abierto tapando la página mientras el foco sigue por el header. Sin `relatedTarget` (cambio de
                // ventana, clic en una zona sin foco) no se hace nada: el clic fuera ya lo resuelve `@click.outside`.
                alSalirElFoco(evento) {
                    const destino = evento.relatedTarget;
                    if (this.abierto && destino && !this.$root.contains(destino)) this.cerrar(false);
                },

                // Cerrar el panel = ya las vio: el badge desaparece y, al volver a abrirlo, las filas ya no tienen el
                // punto azul (ver `abrir`). Solo hay aviso al servidor si había novedades (a lo más uno por página).
                marcarVistas() {
                    if (this.pendientes === 0 && this.nuevas.length === 0) return;
                    this.pendientes = 0;
                    this.vistas = true;
                    this.avisarVistas();
                },

                // POST fire-and-forget. `keepalive` hace que la petición sobreviva aunque la página se descargue (clic en
                // "Ver perfil →" con el panel abierto). Si falla, la UI no cambia: el badge volvería en la próxima carga.
                avisarVistas() {
                    if (!this.urlVistas) return;
                    try {
                        fetch(this.urlVistas, {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': this.csrf },
                            body: JSON.stringify({ corte: this.corte }),
                            credentials: 'same-origin',
                            keepalive: true,
                        }).catch(() => {});
                    } catch (error) {
                        // fetch no disponible o argumentos rechazados: no se avisa y la página sigue normal
                    }
                },

                // Salir de la página con el panel abierto (clic en un enlace, recarga, cerrar la pestaña) no pasa por
                // "cerrar": se cierra aquí para que el badge no reaparezca en la página siguiente.
                alSalirDeLaPagina() {
                    if (this.abierto) this.cerrar(false);
                },

                // Scroll y resize disparan muchos eventos: se recalcula una vez por cuadro
                programarReubicar() {
                    if (!this.abierto || cuadro) return;
                    cuadro = requestAnimationFrame(() => { cuadro = 0; this.reubicar(); });
                },

                // El panel es `position: absolute` dentro del contenedor de la campana (se mueve con la página). Aquí se
                // fijan: su ancho, la posición horizontal (relativa a ese contenedor), la flecha y el alto máximo.
                // Todo se escribe directo en el elemento: no depende de clases de Tailwind ni de otro contenedor.
                reubicar() {
                    const panel = this.$refs.panel;
                    const tarjeta = this.$refs.tarjeta;
                    const boton = this.$refs.boton;
                    if (!this.abierto || !panel || !tarjeta || !boton) return;

                    const ventana = document.documentElement;
                    const ancho = Math.min(ANCHO_MAX, ventana.clientWidth - 2 * MARGEN);
                    panel.style.width = `${ancho}px`;
                    panel.style.marginTop = `${ALTO_FLECHA}px`;

                    // Horizontal: la flecha cae sobre el centro de la campana. Si el panel no cabe así, se corre hacia
                    // dentro de la ventana y la flecha sigue apuntando a la campana.
                    const b = boton.getBoundingClientRect();
                    const origen = this.$root.getBoundingClientRect(); // desde aquí cuenta el `left` del panel
                    const centro = b.left + b.width / 2;
                    const izquierda = entre(centro - DESFASE_FLECHA, MARGEN, Math.max(MARGEN, ventana.clientWidth - ancho - MARGEN));
                    const flecha = entre(centro - izquierda, MARGEN_FLECHA, Math.max(MARGEN_FLECHA, ancho - MARGEN_FLECHA));
                    panel.style.left = `${Math.round(izquierda - origen.left)}px`;
                    panel.style.setProperty('--campana-flecha', `${Math.round(flecha)}px`);
                    panel.style.transformOrigin = `${Math.round(flecha)}px 0`; // la animación de entrada crece desde la flecha

                    // Vertical: el panel no baja más allá de la ventana (ni de la navbar inferior en mobile)
                    const reserva = window.matchMedia(MQ_NAVBAR_INFERIOR).matches ? RESERVA_NAVBAR_INFERIOR : MARGEN;
                    const alto = ventana.clientHeight - (b.bottom + ALTO_FLECHA) - reserva;
                    tarjeta.style.maxHeight = `${Math.max(ALTO_MIN, Math.floor(alto))}px`;

                    this.ajustarLista();
                },

                // La ventana de la lista mide exactamente lo que miden sus primeras 5 filas (no un valor fijo en px:
                // así no asoma un pedazo de la 6ª fila si cambia la tipografía o el tamaño de texto). Con menos de 5
                // filas la lista mide lo que ocupan.
                ajustarLista() {
                    const lista = this.$refs.lista;
                    if (!lista) return;
                    const filas = lista.querySelectorAll('[data-campana-fila]');
                    if (!filas.length) return;
                    const ultima = filas[Math.min(FILAS_VISIBLES, filas.length) - 1];
                    lista.style.maxHeight = `${ultima.offsetTop + ultima.offsetHeight}px`;
                },
            };
        });
    });
})();