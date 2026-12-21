/*
    Revisión de una alerta desde la ficha del alumno — componente Alpine `revisionAlerta`.
    Lo usa alertas/templates/alertas/components/ficha/fila-alerta.html (se carga con un <script> normal ANTES de que
    arranque Alpine, que va con `defer` en base.html; por eso alcanza con registrar el componente en `alpine:init`).

    Flujo: "Marcar como revisada" abre un cuadro con la nota (opcional) → "Confirmar revisión" envía un POST a `url`
    (/alertas/<id>/revisar/) con { nota } y la cabecera X-CSRFToken → si el servidor responde ok, la fila pasa a
    "Revisada por …" sin recargar la página; si no, el motivo se muestra en el mismo cuadro y la nota no se pierde.

    Configuración (la entrega fila-alerta.html):
      url         endpoint POST de la revisión
      csrf        token CSRF para la cabecera X-CSRFToken
      notaMaxima  largo máximo de la nota (el mismo del servidor, alertas_service.NOTA_MAXIMA)

    Accesibilidad: el botón anuncia si el cuadro está abierto (aria-expanded), el error se anuncia (role="alert"), Esc cierra el
    cuadro, y el foco va a la nota al abrir, al botón al cancelar y al resultado al confirmar.
*/
(() => {
    'use strict';

    const MENSAJE_RED = 'No se pudo conectar con el servidor. Revisa tu conexión e intenta de nuevo.';
    const MENSAJE_GENERICO = 'No se pudo guardar la revisión. Recarga la página e intenta de nuevo.';

    // Errores de los que reintentar no sirve: el botón de confirmar queda desactivado hasta que se recargue la página.
    const SIN_REINTENTO = new Set([
        'sin_funcionario', 'sin_permiso', 'fuera_de_alcance', 'alerta_cerrada', 'ya_revisada', 'no_encontrada',
    ]);

    const mensajes = (notaMaxima) => ({
        sin_funcionario: 'No se pudo identificar a la persona que revisa.',
        sin_permiso: 'No tienes permiso para revisar alertas.',
        fuera_de_alcance: 'Esta alerta es de un curso fuera de tu alcance.',
        alerta_cerrada: 'La alerta ya se cerró. Recarga la página para ver su estado.',
        ya_revisada: 'Otra persona ya revisó esta alerta. Recarga la página para ver la revisión.',
        no_encontrada: 'La alerta ya no existe. Recarga la página.',
        nota_invalida: `La nota no puede superar los ${notaMaxima} caracteres.`,
    });

    // "2026-12-21T10:30:15.123456-03:00" → "21/12/2026 10:30": la hora local del servidor, igual que la plantilla.
    const fechaLegible = (iso) => {
        const partes = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(String(iso || ''));
        return partes ? `${partes[3]}/${partes[2]}/${partes[1]} ${partes[4]}:${partes[5]}` : '';
    };

    document.addEventListener('alpine:init', () => {
        Alpine.data('revisionAlerta', (config = {}) => ({
            url: String(config.url || ''),
            csrf: String(config.csrf || ''),
            notaMaxima: Number(config.notaMaxima) || 1000,

            abierta: false,    // cuadro de la nota visible
            enviando: false,   // petición en curso (evita el doble envío)
            bloqueada: false,  // el servidor rechazó por un motivo que no se arregla reintentando
            error: '',
            nota: '',

            // Resultado (se llena con la respuesta del servidor)
            revisada: false,
            revisadaPor: '',
            fechaRevision: '',
            notaGuardada: '',

            abrir() {
                this.abierta = true;
                this.error = '';
                this.$nextTick(() => this.$refs.nota && this.$refs.nota.focus());
            },

            cancelar() {
                if (this.enviando) return;
                this.abierta = false;
                this.error = '';
                this.nota = '';
                this.$nextTick(() => this.$refs.abrir && this.$refs.abrir.focus());
            },

            async confirmar() {
                if (this.enviando || this.bloqueada) return;
                this.enviando = true;
                this.error = '';
                try {
                    const respuesta = await fetch(this.url, {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': this.csrf },
                        body: JSON.stringify({ nota: this.nota }),
                    });
                    let datos = null;
                    try {
                        datos = await respuesta.json();
                    } catch (_) {
                        datos = null; // p. ej. la página de error CSRF, que es HTML
                    }
                    if (respuesta.ok && datos && datos.ok && datos.alerta) {
                        this.registrar(datos.alerta);
                    } else {
                        this.fallar(datos && datos.error);
                    }
                } catch (_) {
                    this.error = MENSAJE_RED;
                } finally {
                    this.enviando = false;
                }
            },

            registrar(alerta) {
                this.revisadaPor = String(alerta.funcionario_revisa || '');
                this.fechaRevision = fechaLegible(alerta.fecha_revision);
                this.notaGuardada = String(alerta.nota || '');
                this.revisada = true;
                this.abierta = false;
                this.$nextTick(() => this.$refs.resultado && this.$refs.resultado.focus());
            },

            fallar(codigo) {
                this.error = mensajes(this.notaMaxima)[codigo] || MENSAJE_GENERICO;
                this.bloqueada = SIN_REINTENTO.has(codigo);
            },
        }));
    });
})();
