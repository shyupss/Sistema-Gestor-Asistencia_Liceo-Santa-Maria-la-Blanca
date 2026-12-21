/*
    Estado de la página "Configuración de alertas" (H15).
    Un único estado compartido por desktop y mobile, y por ambas pestañas.

    Los datos iniciales llegan del servidor con json_script (#datos-config-alertas):
      config:   lo que se edita y se guarda (período, destinatarios, frecuencia, meta, niveles).
      catalogo: solo lectura (roles y funcionarios disponibles); config guarda sus ids.

    Cambios sin guardar: al cargar se guarda un snapshot de `config`. Hay cambios mientras el estado
    actual difiera del snapshot (comparación profunda); si el usuario revierte todo a mano, dejan de haberlos.

    Estados vacíos y de error:
      - Si el json_script falta o viene con otra forma, la página no se rompe: errorCarga muestra un aviso con
        "Recargar" y el formulario queda oculto (leerDatos).
      - Si una librería externa no carga: sin Lucide no hay íconos (el texto sigue ahí), sin flatpickr las fechas
        pasan al selector nativo del navegador y sin SortableJS los niveles se reordenan con el teclado (desktop) o con
        los botones Subir / Bajar de las tarjetas (mobile).
      - Guardar: POST a la URL de data-url-guardar (la pone la plantilla) con la cabecera X-CSRFToken. El código de
        error del backend se traduce a un mensaje (MENSAJES_ERROR_GUARDADO, mensajeDeError).

    Regla con Lucide: los íconos dinámicos se dibujan con refrescarIconos() (limitado a esta página)
    y NO deben llevar bindings de Alpine en el <i>: si hace falta, el binding va en un <span> envoltorio.
*/
document.addEventListener('alpine:init', () => {
    const MODOS = [
        { valor: 'diario', etiqueta: 'Diario' },
        { valor: 'semanal', etiqueta: 'Semanal' },
        { valor: 'mensual', etiqueta: 'Mensual' },
    ];
    const OPCION_DIARIO = [{ valor: 'todos', etiqueta: 'Todos los días hábiles' }];
    const DIAS_SEMANA = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes']
        .map((etiqueta, i) => ({ valor: i + 1, etiqueta }));
    const OPCIONES_MENSUAL = [
        { valor: 'primer_habil', etiqueta: 'Primer día hábil' },
        { valor: 'ultimo_habil', etiqueta: 'Último día hábil' },
        { valor: 'dia_mes', etiqueta: 'Día del mes' },
    ];

    // Qué partes del contrato guarda hoy el backend (H15, alcance A: solo "Notificar a" por rol). Con `false` el control
    // no se muestra y el estado lo manda vacío. Para activarlo, el backend debe guardarlo y aquí se cambia el valor.
    const SOPORTE = { destinatariosGenerales: false, funcionariosPorNivel: false };

    // ---------- Niveles de umbral
    const MIN_NIVELES = 2;
    const MAX_NIVELES = 8;
    const NOMBRE_MAX = 20; // Estado.nombre: máx. 20 caracteres y único
    const RESALTADO_MS = 1200; // cuánto se resaltan los porcentajes que cambian al reordenar
    // Reordenar en mobile (pulsación larga). El borde azul de "presionada" aparece PRESION_RETARDO_MS después del toque:
    // así no parpadea cuando el dedo empieza un scroll sobre una tarjeta (esos gestos se mueven antes de ~100 ms).
    const ORDEN_ESPERA_MS = 750; // cuánto hay que mantener presionada una tarjeta para agarrarla
    const ORDEN_TOLERANCIA_PX = 6; // movimiento del dedo que cancela la pulsación larga (es un scroll); lo interpreta Sortable
    const PRESION_RETARDO_MS = 120;
    const CONTROLES_TARJETA = 'input, button, label, [role="switch"]'; // no inician el arrastre (ni el borde de presión)
    // Barra de umbrales
    const BARRA_SEPARACION_ETIQUETAS = 7; // % mínimo entre dos gotas si aún no se mide la barra (valor de respaldo)
    const BARRA_ETIQUETA_PX = 32; // ancho que ocupa una etiqueta ("92%") más su aire: se convierte a % según el ancho real de la barra
    const BARRA_MARGEN_EXTREMOS = 5; // % desde un extremo en que una gota tapa su etiqueta "0%" / "100%" (desktop)
    // Familias de la paleta (tailwind.config), en el orden en que se asignan a un nivel nuevo
    const FAMILIAS_COLOR = ['rojo', 'amarillo', 'verde', 'azul', 'violeta', 'naranja', 'turquesa', 'rosa'];
    const FAMILIAS = FAMILIAS_COLOR.map((valor) => ({ valor, etiqueta: valor.charAt(0).toUpperCase() + valor.slice(1) }));
    // Los 6 tonos de cada familia, en el orden del selector de color (solo vista informativa)
    const TONOS_COLOR = [
        { clave: 'oscuro', etiqueta: 'Oscuro' },
        { clave: 'DEFAULT', etiqueta: 'Default' },
        { clave: 'suave', etiqueta: 'Suave' },
        { clave: 'fondo', etiqueta: 'Fondo' },
        { clave: 'contraste', etiqueta: 'Contraste' },
        { clave: 'claro', etiqueta: 'Claro' },
    ];

    // ---------- Menús (uno solo para toda la página: popover en desktop, bottom sheet en mobile)
    const MENU_MARGEN = 12; // px mínimos entre el popover y el borde de la ventana
    const MENU_SEPARACION = 12; // px entre el botón que lo abre y el popover (incluye la flecha)
    const MENU_ALTO_MIN = 160; // px: el popover nunca se achica más que esto aunque el espacio sea poco (su lista hace scroll)
    // px entre el borde izquierdo del popover y su flecha cuando hay espacio (valores de partida a ojo: ajustar si el frame difiere)
    const MENU_DESFASE_FLECHA = { color: 52, notificar: 112, rol: 52, funcionario: 52, correo: 52 };
    const MENU_POR_GRUPO = { roles: 'rol', funcionarios: 'funcionario', correos: 'correo' };
    // Qué listas de destinatarios muestra y cuenta cada menú
    const CLAVES_MENU = { notificar: ['roles', 'funcionarios'], rol: ['roles'], funcionario: ['funcionarios'] };
    const CORREO_VALIDO = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    const CORREO_MAX = 254;
    const SELECTOR_ENFOCABLE = 'button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';
    // "Restablecer": Óptimo verde y Adecuado azul (igual que la semilla del backend y el dashboard)
    const NIVELES_DEFECTO = [
        { nombre: 'Crítico', desde: 0, color: 'rojo', emite_alerta: true },
        { nombre: 'Atención', desde: 75, color: 'amarillo', emite_alerta: true },
        { nombre: 'Adecuado', desde: 85, color: 'azul', emite_alerta: false },
        { nombre: 'Óptimo', desde: 95, color: 'verde', emite_alerta: false },
    ];

    // ---------- Estados de error
    const MENSAJE_ERROR_CARGA = 'No se pudo cargar la configuración. Recarga la página; si el problema continúa, avisa a quien administra el sistema.';
    const MENSAJE_ERROR_GUARDADO = 'No se pudo guardar. Inténtalo de nuevo.';
    // Mensaje de la barra según el `error` que devuelva el backend (alertas/views/configuracion.py). `sesion_vencida` lo
    // arma este archivo cuando el servidor responde 403 sin JSON (token CSRF vencido). Cualquier otro código usa
    // MENSAJE_ERROR_GUARDADO. nivel_en_uso y datos_invalidos se completan con el `detalle` (ver mensajeDeError).
    const MENSAJES_ERROR_GUARDADO = {
        sin_conexion: 'No hay conexión con el servidor. Revisa tu internet e inténtalo de nuevo.',
        sin_funcionario: 'No se pudo identificar tu sesión. Vuelve a iniciar sesión y guarda de nuevo.',
        sin_permiso: 'No tienes permiso para cambiar esta configuración.',
        solicitud_invalida: 'El servidor no entendió la solicitud. Recarga la página e inténtalo de nuevo.',
        datos_invalidos: 'El servidor rechazó algunos datos. Revisa los campos e inténtalo de nuevo.',
        nivel_en_uso: 'No se puede eliminar un nivel que tiene alumnos, historial o alertas asociados.',
        sesion_vencida: 'La página quedó desactualizada. Recárgala e inténtalo de nuevo.',
        servidor: 'Ocurrió un error en el servidor. Inténtalo de nuevo en unos minutos.',
    };
    const ANUNCIO_RETARDO_MS = 60; // el aviso se vacía y se vuelve a escribir: así se lee aunque repita el anterior

    // Datos para que la página no se rompa si el servidor no entregó una configuración válida (ver leerDatos)
    const datosRespaldo = () => ({
        config: {
            periodo: { desde: '', hasta: '' },
            destinatarios: { roles: [], funcionarios: [], correos: [] },
            frecuencia: { modo: 'semanal', dia_semana: 1, mensual_tipo: 'primer_habil', dia_mes: 1 },
            meta: 85,
            niveles: NIVELES_DEFECTO.map((n, i) => ({ ...n, id: i + 1, notificar: { roles: [], funcionarios: [] } })),
        },
        catalogo: { roles: [], funcionarios: [] },
    });
    const datosValidos = (d) => Boolean(d && d.config && d.catalogo
        && d.config.periodo && d.config.destinatarios && d.config.frecuencia
        && Array.isArray(d.config.niveles) && d.config.niveles.length >= MIN_NIVELES
        && Array.isArray(d.catalogo.roles) && Array.isArray(d.catalogo.funcionarios));

    // Lee el json_script. Si falta o no tiene la forma esperada devuelve datos de respaldo y marca el error.
    const leerDatos = () => {
        try {
            const datos = JSON.parse(document.getElementById('datos-config-alertas').textContent);
            if (datosValidos(datos)) return { datos: { ...datos, config: normalizarConfig(datos.config) }, errorCarga: '' };
            console.error('[configAlertas] los datos no tienen la forma esperada', datos);
        } catch (error) {
            console.error('[configAlertas] no se pudieron leer los datos', error);
        }
        return { datos: datosRespaldo(), errorCarga: MENSAJE_ERROR_CARGA };
    };

    // Hex de una familia/tono leído de tailwind.config. Lo dinámico por nivel se pinta con :style y no con
    // clases (bg-rojo...) para no depender de que Tailwind las genere si algún día se migra a un build con purga.
    const tonoColor = (familia, tono = 'DEFAULT') => {
        const colores = (typeof tailwind !== 'undefined' && tailwind.config?.theme?.extend?.colors) || {};
        return (colores[familia] || {})[tono] || '#B1B1B1'; // gris-iconos si la familia no existe
    };
    const porcentaje = (n) => (Number.isFinite(n) ? `${n}%` : '—');
    const nombreVisible = (nivel) => String(nivel.nombre).trim() || '(sin nombre)';
    // Para buscar sin distinguir mayúsculas ni tildes ("maria" encuentra "María")
    const normalizar = (texto) => String(texto).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim();
    // Lado del botón en que se abre el popover: abajo si cabe entero; si no, arriba si cabe; si no cabe en ninguno,
    // el lado con más espacio (el contenido del popover hace scroll dentro de ese espacio).
    const elegirLado = (alto, espacioAbajo, espacioArriba) => {
        if (alto <= espacioAbajo) return 'abajo';
        if (alto <= espacioArriba) return 'arriba';
        return espacioAbajo >= espacioArriba ? 'abajo' : 'arriba';
    };
    // Controles visibles dentro de `raiz` (offsetParent null = oculto con display:none)
    const enfocables = (raiz) => [...raiz.querySelectorAll(SELECTOR_ENFOCABLE)].filter((el) => el.offsetParent !== null);

    // Entero dentro de [min, max]; si el valor está vacío o no es número, devuelve `previo`.
    const enteroEnRango = (valor, min, max, previo) => {
        if (valor === '' || valor === null || valor === undefined) return previo;
        const n = Math.round(Number(valor));
        return Number.isNaN(n) ? previo : Math.min(max, Math.max(min, n));
    };

    // El estado guarda las fechas en ISO (AAAA-MM-DD); flatpickr las muestra como dd/mm/aaaa.
    const aFecha = (iso) => flatpickr.parseDate(iso, 'Y-m-d');
    const aIso = (fecha) => flatpickr.formatDate(fecha, 'Y-m-d');

    // Copia profunda (también desde un proxy reactivo de Alpine).
    const clonar = (valor) => JSON.parse(JSON.stringify(valor));

    // Forma canónica para comparar: claves ordenadas, y arreglos de valores simples ordenados (son
    // conjuntos: ids de roles/funcionarios, correos). Los arreglos de objetos (niveles) conservan su orden.
    const canonico = (valor) => {
        if (Array.isArray(valor)) {
            const items = valor.map(canonico);
            return items.every((x) => x === null || typeof x !== 'object') ? items.sort() : items;
        }
        if (valor && typeof valor === 'object') {
            return Object.fromEntries(Object.keys(valor).sort().map((k) => [k, canonico(valor[k])]));
        }
        return valor;
    };
    const firmar = (valor) => JSON.stringify(canonico(valor));

    // El backend entrega las fechas vacías del período como null; en el estado (y en los campos) son ''.
    const normalizarConfig = (config) => {
        const copia = clonar(config);
        copia.periodo = { desde: copia.periodo.desde || '', hasta: copia.periodo.hasta || '' };
        return copia;
    };

    const leerCookie = (nombre) => {
        const par = document.cookie.split('; ').find((c) => c.startsWith(`${nombre}=`));
        return par ? decodeURIComponent(par.slice(nombre.length + 1)) : '';
    };

    // Error de guardado: `codigo` es el `error` del JSON del backend (o sin_conexion / sesion_vencida / servidor) y
    // `detalle` lo que haya mandado.
    const fallaDeGuardado = (codigo, detalle) => Object.assign(new Error(codigo || 'No se pudo guardar'), { codigo, detalle });

    // Texto de la barra para un error de guardado
    const mensajeDeError = (error) => {
        const codigo = error && error.codigo;
        const detalle = (error && error.detalle) || {};
        const base = MENSAJES_ERROR_GUARDADO[codigo] || MENSAJE_ERROR_GUARDADO;
        if (codigo === 'nivel_en_uso' && Array.isArray(detalle.niveles) && detalle.niveles.length) {
            const nombres = detalle.niveles.map((n) => `«${n.nombre}»`).join(', ');
            return detalle.niveles.length === 1
                ? `No se puede eliminar el nivel ${nombres}: tiene alumnos, historial o alertas asociados. Usa "Descartar" para recuperarlo y vuelve a guardar.`
                : `No se pueden eliminar los niveles ${nombres}: tienen alumnos, historial o alertas asociados. Usa "Descartar" para recuperarlos y vuelve a guardar.`;
        }
        if (codigo === 'datos_invalidos' && detalle.mensaje) return `${base} (${detalle.campo}: ${detalle.mensaje})`;
        return base;
    };

    Alpine.data('configAlertas', () => {
        const { datos, errorCarga } = leerDatos();
        // Ids de los niveles creados en esta sesión: negativos hasta que el backend asigne el real
        let idTemporal = 0;
        let temporizadorResaltado = null;
        // Botón que abrió el menú (para ubicarlo y devolverle el foco). Fuera del estado reactivo: es un elemento del DOM
        let anclaMenu = null;

        return {
            seccionActiva: 'general', // solo mobile: 'general' | 'umbrales'
            errorCarga, // '' si los datos cargaron bien; si no, el aviso (y la página muestra solo eso)
            estado: datos.config,
            catalogo: datos.catalogo,
            modos: MODOS,
            soporta: { ...SOPORTE },
            // Últimos valores válidos, para restaurar un campo numérico que quedó vacío
            metaValida: datos.config.meta,
            diaMesValido: datos.config.frecuencia.dia_mes,
            // Estado original (o último guardado) y su firma para comparar
            snapshot: clonar(datos.config),
            snapshotFirma: firmar(datos.config),
            guardando: false,
            errorGuardado: '',
            // Aviso para lectores de pantalla (cambios pendientes, guardado, descartado, nivel agregado o eliminado)
            anuncioEstado: '',
            // Ancho en px de la fila de marcas de la barra de umbrales (0 = aún no medido). Ver medirMarcas
            anchoMarcas: 0,
            // Reordenar niveles: id → { desde, hasta } de lo que cambió en el último movimiento (resaltado ~1 s),
            // si se está arrastrando (para que los menús de la etapa 6 se cierren) y el aviso para lectores de pantalla
            resaltados: {},
            arrastrando: false,
            anuncioOrden: '',
            // Menú abierto: `tipo` es 'notificar' | 'color' | 'rol' | 'funcionario' | 'correo'; `nivelId` solo en
            // los de un nivel; `lado` es dónde queda el popover respecto de su botón ('abajo' | 'arriba'; en mobile no
            // se usa). Al cerrar solo cambia `abierto` (el contenido se queda mientras se desvanece).
            menu: { abierto: false, tipo: null, nivelId: null, lado: 'abajo' },
            familias: FAMILIAS,
            tonos: TONOS_COLOR,
            busquedaFuncionario: '',
            correoNuevo: '',
            errorCorreo: '',

            init() {
                this.refrescarIconos();
                // Al agregar o quitar chips, el botón "+" se mueve: el popover abierto lo sigue
                this.$watch('estado.destinatarios', () => { this.refrescarIconos(); this.reubicarSiAbierto(); });
                this.$watch('estado.niveles', () => { this.refrescarIconos(); this.reubicarSiAbierto(); });
                this.$watch('arrastrando', (arrastrando) => { if (arrastrando) this.cerrarMenu(false); });
                this.$watch('estado.meta', (v) => { if (typeof v === 'number') this.metaValida = v; });
                this.$watch('estado.frecuencia.dia_mes', (v) => { if (typeof v === 'number') this.diaMesValido = v; });
                this.$watch('hayCambios', (hay) => { if (hay) this.anunciar('Hay cambios sin guardar.'); });
                // Si hay cambios sin guardar, el navegador pregunta antes de cerrar la pestaña o salir de la página
                window.addEventListener('beforeunload', (evento) => {
                    if (!this.hayCambios) return;
                    evento.preventDefault();
                    evento.returnValue = ''; // algunos navegadores lo exigen para mostrar su aviso
                });
                // Ancho de la fila de marcas de la barra: ahí se decide qué etiquetas bajan de línea
                this.$nextTick(() => {
                    this.medirMarcas();
                    const el = this.$refs && this.$refs.marcas;
                    if (el && typeof ResizeObserver === 'function') new ResizeObserver(() => this.medirMarcas()).observe(el);
                });
            },

            // Mide la fila de marcas de la barra. Si está oculta (pestaña "General" en mobile) mide 0 y se conserva lo anterior
            medirMarcas() {
                const el = this.$refs && this.$refs.marcas;
                if (el && el.clientWidth > 0) this.anchoMarcas = Math.round(el.clientWidth);
            },

            // Dibuja los íconos Lucide nuevos (chips, filas de niveles). Limitado a esta página: un
            // createIcons() global reemplaza también los SVG ya dibujados y rompe bindings de Alpine en otros
            // componentes (ej. el "+" animado del navbar mobile).
            refrescarIconos() {
                if (typeof lucide === 'undefined') return; // sin la librería no hay íconos, pero el resto funciona
                this.$nextTick(() => lucide.createIcons({ root: this.$root }));
            },

            // Escribe un aviso en la región en vivo (role="status") de la página, para lectores de pantalla
            anunciar(texto) {
                this.anuncioEstado = '';
                setTimeout(() => { this.anuncioEstado = texto; }, ANUNCIO_RETARDO_MS);
            },

            // ---------- Cambios sin guardar (barra flotante)
            get hayCambios() {
                return firmar(this.estado) !== this.snapshotFirma;
            },

            // Errores que bloquean Guardar: período y niveles (rangos y nombres)
            get hayErrores() {
                return this.errorPeriodo !== '' || this.mensajeErrorNiveles !== '';
            },

            // Restaura todos los campos al snapshot (los pickers y chips se actualizan solos)
            descartar() {
                this.estado = clonar(this.snapshot);
                this.errorGuardado = '';
                this.anunciar('Cambios descartados.');
            },

            // Envía la configuración y, si sale bien, lo guardado pasa a ser el nuevo snapshot (y oculta la barra)
            async guardar() {
                if (this.errorCarga || this.guardando || this.hayErrores || !this.hayCambios) return;
                this.guardando = true;
                this.errorGuardado = '';
                try {
                    const config = clonar(this.estado);
                    config.niveles.forEach((n) => { n.nombre = n.nombre.trim(); });
                    const guardado = await this.enviarConfiguracion(config);
                    this.snapshot = clonar(guardado);
                    this.snapshotFirma = firmar(guardado);
                    this.estado = clonar(guardado); // por si el backend normaliza algo (ej. ids de niveles nuevos)
                    this.anunciar('Configuración guardada.');
                } catch (error) {
                    this.errorGuardado = mensajeDeError(error);
                } finally {
                    this.guardando = false;
                }
            },

            // Envía el `config` completo y devuelve lo que quedó guardado (con los ids reales de los niveles nuevos).
            //   Niveles: los que no vengan en `niveles` se eliminan; los de id negativo son nuevos; el primer nivel
            //   siempre llega con desde = 0. Si falla lanza un Error con `codigo` (el `error` del JSON del backend,
            //   'sin_conexion' si fetch rechaza, 'sesion_vencida' si un 403 no trae JSON, 'servidor' si la respuesta
            //   no es la esperada) y `detalle`. guardar() lo traduce a mensaje.
            async enviarConfiguracion(config) {
                const url = this.$root && this.$root.dataset ? this.$root.dataset.urlGuardar : '';
                if (!url) throw fallaDeGuardado('servidor');
                let respuesta;
                try {
                    respuesta = await fetch(url, {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': leerCookie('csrftoken') },
                        body: JSON.stringify(config),
                    });
                } catch (_) {
                    throw fallaDeGuardado('sin_conexion');
                }
                let cuerpo = null;
                try {
                    cuerpo = await respuesta.json();
                } catch (_) {
                    cuerpo = null; // p. ej. la página de error CSRF, que es HTML
                }
                if (respuesta.ok && cuerpo && cuerpo.ok === true && datosValidos({ config: cuerpo.config, catalogo: this.catalogo })) {
                    return normalizarConfig(cuerpo.config);
                }
                let codigo = cuerpo && typeof cuerpo.error === 'string' ? cuerpo.error : '';
                if (!codigo) codigo = respuesta.status === 403 ? 'sesion_vencida' : (respuesta.ok || respuesta.status >= 500 ? 'servidor' : '');
                throw fallaDeGuardado(codigo, cuerpo && cuerpo.detalle);
            },

            // ---------- Período de envío
            // flatpickr sobre un <input>: muestra dd/mm/aaaa y mantiene estado.periodo[campo] en ISO.
            iniciarFecha(el, campo) {
                if (typeof flatpickr === 'undefined') {
                    // Sin flatpickr (CDN caído): el campo pasa a ser el selector de fecha nativo del navegador
                    el.type = 'date';
                    el.value = this.estado.periodo[campo];
                    el.addEventListener('change', () => { this.estado.periodo[campo] = el.value; });
                    this.$watch(`estado.periodo.${campo}`, (iso) => { if (el.value !== iso) el.value = iso; });
                    return;
                }
                const fp = flatpickr(el, {
                    locale: 'es',
                    dateFormat: 'd/m/Y',
                    defaultDate: aFecha(this.estado.periodo[campo]),
                    disableMobile: true, // mismo calendario con tema en mobile, no el nativo
                    onChange: ([fecha]) => {
                        this.estado.periodo[campo] = fecha ? aIso(fecha) : '';
                    },
                });
                // Si el estado cambia desde afuera (Descartar, Guardar), reflejarlo sin disparar onChange
                this.$watch(`estado.periodo.${campo}`, (iso) => {
                    const actual = fp.selectedDates[0];
                    if (!actual || aIso(actual) !== iso) fp.setDate(aFecha(iso), false);
                });
            },

            // Una fecha vacía no limita ese extremo: solo se compara si están las dos
            get errorPeriodo() {
                const { desde, hasta } = this.estado.periodo;
                return desde && hasta && desde > hasta ? 'La fecha de inicio no puede ser posterior a la de término.' : '';
            },

            // Vacía una fecha del período (sin límite en ese extremo); el campo se actualiza con el $watch de iniciarFecha
            limpiarFecha(campo) {
                this.estado.periodo[campo] = '';
            },

            // ---------- Destinatarios
            // Chips de un grupo ('roles' | 'funcionarios' | 'correos') como [{ valor, texto }]
            itemsDestinatarios(clave) {
                const valores = this.estado.destinatarios[clave];
                if (clave === 'correos') return valores.map((correo) => ({ valor: correo, texto: correo }));
                const catalogo = this.catalogo[clave];
                return valores.map((id) => ({
                    valor: id,
                    texto: (catalogo.find((x) => x.id === id) || {}).nombre ?? 'Desconocido',
                }));
            },

            quitarDestinatario(clave, valor) {
                this.estado.destinatarios[clave] = this.estado.destinatarios[clave].filter((v) => v !== valor);
            },

            // Al quitar un chip su botón desaparece y el foco se perdería: pasa al "+" del mismo grupo.
            // Se llama con el botón "×" ANTES de quitar el chip (después ya no está en el DOM).
            enfocarMas(boton) {
                const grupo = boton && boton.closest('[data-chips]');
                this.$nextTick(() => {
                    const mas = grupo && grupo.querySelector('[data-mas]');
                    if (mas) mas.focus();
                });
            },

            // ---------- Frecuencia de reportes
            // El combobox "Día de envío" cambia de contenido según el modo:
            //   diario → deshabilitado; semanal → día de la semana; mensual → tipo de día del mes.
            get opcionesDia() {
                const modo = this.estado.frecuencia.modo;
                if (modo === 'semanal') return DIAS_SEMANA;
                if (modo === 'mensual') return OPCIONES_MENSUAL;
                return OPCION_DIARIO;
            },

            get diaEnvio() {
                const f = this.estado.frecuencia;
                if (f.modo === 'semanal') return f.dia_semana;
                if (f.modo === 'mensual') return f.mensual_tipo;
                return 'todos';
            },

            set diaEnvio(valor) {
                const f = this.estado.frecuencia;
                if (f.modo === 'semanal') f.dia_semana = valor;
                else if (f.modo === 'mensual') f.mensual_tipo = valor;
            },

            get diaEnvioDeshabilitado() {
                return this.estado.frecuencia.modo === 'diario';
            },

            // El número 1-31 solo aplica en mensual con "Día del mes" (31 = último día de cada mes)
            get diaMesVisible() {
                const f = this.estado.frecuencia;
                return f.modo === 'mensual' && f.mensual_tipo === 'dia_mes';
            },

            ajustarDiaMes() {
                const f = this.estado.frecuencia;
                f.dia_mes = enteroEnRango(f.dia_mes, 1, 31, this.diaMesValido);
            },

            // ---------- Meta de asistencia
            // `fin` = el usuario terminó de escribir: un campo vacío vuelve al último valor válido.
            ajustarMeta(fin = false) {
                if (this.estado.meta === '' && !fin) return; // todavía está escribiendo
                this.estado.meta = enteroEnRango(this.estado.meta, 0, 100, this.metaValida);
            },

            // ---------- Niveles de umbral
            // Cada nivel: { id, nombre, desde, color, emite_alerta, notificar: { roles: [ids], funcionarios: [ids] } }.
            // `desde` es lo único que se edita del rango: "Hasta" se deriva del `desde` del nivel siguiente
            // (el último llega a 100%), así que los rangos nunca se superponen ni dejan huecos.

            // Hex de la familia de color de un nivel: 'DEFAULT' para el swatch; 'fondo' y 'oscuro' para el badge
            tono(familia, tono = 'DEFAULT') {
                return tonoColor(familia, tono);
            },

            // "Hasta" del nivel i (derivado). Un `desde` vacío o inválido en el siguiente se ve como "—".
            textoHasta(i) {
                const niveles = this.estado.niveles;
                if (i >= niveles.length - 1) return '100%';
                return `< ${porcentaje(niveles[i + 1].desde)}`;
            },

            // Badge de las tarjetas mobile: el rango resumido ("< 75%"; el último nivel, "≥ 95%")
            textoBadge(i) {
                const niveles = this.estado.niveles;
                if (!niveles[i]) return ''; // fila que se está quitando (x-for)
                if (i === niveles.length - 1) return `≥ ${porcentaje(niveles[i].desde)}`;
                return this.textoHasta(i);
            },

            // Errores por nivel, en el mismo orden que estado.niveles: { nombre, desde } con el mensaje o ''.
            // El primer nivel no valida `desde`: está fijo en 0 (su input va deshabilitado).
            get erroresNiveles() {
                const niveles = this.estado.niveles;
                const claves = niveles.map((n) => String(n.nombre).trim().toLowerCase());
                return niveles.map((n, i) => {
                    const nombre = String(n.nombre).trim();
                    let errorNombre = '';
                    if (!nombre) errorNombre = 'Cada nivel necesita un nombre.';
                    else if (nombre.length > NOMBRE_MAX) errorNombre = `El nombre puede tener hasta ${NOMBRE_MAX} caracteres.`;
                    else if (claves.filter((c) => c === claves[i]).length > 1) errorNombre = 'Los nombres de los niveles no pueden repetirse.';

                    let errorDesde = '';
                    if (i > 0) {
                        const previo = niveles[i - 1].desde;
                        if (!Number.isInteger(n.desde) || n.desde < 0 || n.desde > 99) {
                            errorDesde = 'El valor "Desde" debe ser un número entero entre 0 y 99.';
                        } else if (Number.isInteger(previo) && n.desde <= previo) {
                            errorDesde = 'Cada nivel debe comenzar por encima del nivel anterior.';
                        }
                    }
                    return { nombre: errorNombre, desde: errorDesde };
                });
            },

            // Los bindings de una fila pueden evaluarse un instante después de que se quitó (x-for): sin romper
            errorNombre(i) { return (this.erroresNiveles[i] || {}).nombre || ''; },
            errorDesde(i) { return (this.erroresNiveles[i] || {}).desde || ''; },

            // Primer error de los niveles (para el pie de la tabla); '' si no hay
            get mensajeErrorNiveles() {
                for (const e of this.erroresNiveles) {
                    if (e.nombre || e.desde) return e.nombre || e.desde;
                }
                return '';
            },

            // "+ Nivel": hasta 8 niveles y mientras el último empiece antes del 99% (el nuevo va a la mitad)
            get puedeAgregarNivel() {
                const niveles = this.estado.niveles;
                return niveles.length < MAX_NIVELES && Number.isInteger(niveles[niveles.length - 1].desde)
                    && niveles[niveles.length - 1].desde < 99;
            },

            // Por qué "+ Nivel" está deshabilitado (si el motivo es un error de "Desde", ya lo explica el pie)
            get motivoNoAgregar() {
                const niveles = this.estado.niveles;
                if (niveles.length >= MAX_NIVELES) return `Máximo de ${MAX_NIVELES} niveles.`;
                const ultimo = niveles[niveles.length - 1].desde;
                if (Number.isInteger(ultimo) && ultimo >= 99) return 'El último nivel ya empieza en 99%: no queda espacio para otro.';
                return '';
            },

            get puedeEliminarNivel() {
                return this.estado.niveles.length > MIN_NIVELES;
            },

            agregarNivel() {
                if (!this.puedeAgregarNivel) return;
                const niveles = this.estado.niveles;
                const nombres = niveles.map((n) => String(n.nombre).trim().toLowerCase());
                let numero = niveles.length + 1;
                while (nombres.includes(`nivel ${numero}`)) numero++;
                const usados = niveles.map((n) => n.color);
                niveles.push({
                    id: --idTemporal, // un id negativo = nivel nuevo; el backend devuelve el real al guardar
                    nombre: `Nivel ${numero}`,
                    desde: Math.round((niveles[niveles.length - 1].desde + 100) / 2),
                    color: FAMILIAS_COLOR.find((c) => !usados.includes(c)) || FAMILIAS_COLOR[0],
                    emite_alerta: false,
                    notificar: { roles: [], funcionarios: [] },
                });
                this.anunciar(`Nivel agregado: Nivel ${numero}. Ahora hay ${niveles.length} niveles.`);
                // Con teclado o mouse el foco va al nombre del nivel nuevo para renombrarlo. Con dedo no: abriría el
                // teclado virtual sin que el usuario lo pida.
                if (!window.matchMedia('(pointer: coarse)').matches) {
                    this.$nextTick(() => {
                        if (!this.$root || !this.$root.querySelectorAll) return;
                        const nombres = [...this.$root.querySelectorAll('[data-nombre-nivel]')].filter((el) => el.offsetParent !== null);
                        const ultimo = nombres[nombres.length - 1];
                        if (ultimo) { ultimo.focus(); ultimo.select(); }
                    });
                }
            },

            // El nivel anterior absorbe el rango (su "Hasta" pasa a ser el "Desde" del que seguía).
            // Si se elimina el primero, el siguiente pasa a empezar en 0.
            // Un nivel con alumnos, historial o alertas no se puede eliminar: el guardado responde 409 nivel_en_uso
            // y la barra avisa cuál (mensajeDeError).
            // `boton` es el botón de eliminar: al desaparecer su fila el foco pasa al cuadro de color del nivel que ocupa
            // ese lugar (o del último). Es un botón: no abre el teclado virtual y nunca queda deshabilitado.
            eliminarNivel(i, boton) {
                if (!this.puedeEliminarNivel) return;
                const nombre = nombreVisible(this.estado.niveles[i]);
                const lista = boton && boton.closest('[data-nivel]') ? boton.closest('[data-nivel]').parentNode : null;
                this.estado.niveles.splice(i, 1);
                if (i === 0) this.estado.niveles[0].desde = 0;
                this.anunciar(`Nivel ${nombre} eliminado. Quedan ${this.estado.niveles.length} niveles.`);
                this.$nextTick(() => {
                    if (!lista) return;
                    const filas = [...lista.children].filter((el) => el.hasAttribute('data-nivel'));
                    const fila = filas[Math.min(i, filas.length - 1)];
                    const destino = fila && fila.querySelector('[data-color-nivel]');
                    if (destino) destino.focus();
                });
            },

            // Vuelve a los 4 niveles por defecto, sin destinatarios. Conserva los ids existentes por posición
            // (los niveles que sobran desaparecen) para no recrear en el backend lo que ya existía.
            restablecerNiveles() {
                const actuales = this.estado.niveles;
                this.estado.niveles = NIVELES_DEFECTO.map((n, i) => ({
                    ...n,
                    id: actuales[i] ? actuales[i].id : --idTemporal,
                    notificar: { roles: [], funcionarios: [] },
                }));
            },

            // ---------- Barra de umbrales (solo lectura: los rangos se editan en la tabla / las tarjetas)
            // Dónde empieza cada nivel en la barra (0-100). Se sanea para dibujar siempre algo coherente aunque
            // haya errores: el primero parte en 0, un "Desde" vacío o fuera de orden se pega al anterior y
            // ninguno pasa de 100.
            get puntosBarra() {
                let previo = 0;
                return this.estado.niveles.map((n, i) => {
                    const pos = i === 0 ? 0 : Math.min(100, Math.max(previo, Number.isFinite(n.desde) ? n.desde : previo));
                    previo = pos;
                    return pos;
                });
            },

            // Si algún "Desde" tiene error, la barra se atenúa (el pie de la sección explica el error)
            get barraAtenuada() {
                return this.erroresNiveles.some((e) => e.desde);
            },

            // Un tramo por nivel: va desde su "Desde" hasta el del siguiente (el último llega a 100)
            get tramosBarra() {
                const puntos = this.puntosBarra;
                return this.estado.niveles.map((n, i) => ({
                    indice: i,
                    nombre: nombreVisible(n),
                    color: n.color,
                    ancho: (i < puntos.length - 1 ? puntos[i + 1] : 100) - puntos[i],
                }));
            },

            // Una gota por umbral intermedio (el "Desde" del nivel 2 en adelante). Toma el color del nivel que
            // termina ahí. Si dos quedan muy juntas, la etiqueta de la segunda baja una línea para no pisarse.
            get gotasBarra() {
                const puntos = this.puntosBarra;
                const niveles = this.estado.niveles;
                const ultimoPorLinea = []; // última posición ocupada en cada línea de etiquetas
                // Separación mínima en %: depende del ancho real de la barra (en 320 px, 7 % son apenas 19 px)
                const separacion = this.anchoMarcas > 0 ? (BARRA_ETIQUETA_PX / this.anchoMarcas) * 100 : BARRA_SEPARACION_ETIQUETAS;
                return niveles.slice(1).map((_, k) => {
                    const i = k + 1;
                    const pos = puntos[i];
                    let linea = ultimoPorLinea.findIndex((ultimo) => pos - ultimo >= separacion);
                    if (linea === -1) linea = ultimoPorLinea.length;
                    ultimoPorLinea[linea] = pos;
                    return { indice: i, pos, texto: porcentaje(pos), color: niveles[i - 1].color, linea };
                });
            },

            // Líneas de etiquetas que ocupan las gotas (da la altura de la fila de marcas)
            get lineasGotas() {
                return this.gotasBarra.reduce((max, g) => Math.max(max, g.linea + 1), 1);
            },

            // Las etiquetas "0%" y "100%" (desktop) se ocultan si una gota queda encima
            get mostrarCeroBarra() {
                return !this.gotasBarra.some((g) => g.pos < BARRA_MARGEN_EXTREMOS);
            },

            get mostrarCienBarra() {
                return !this.gotasBarra.some((g) => g.pos > 100 - BARRA_MARGEN_EXTREMOS);
            },

            // Texto para lectores de pantalla (la barra en sí es decorativa)
            get resumenBarra() {
                const puntos = this.puntosBarra;
                const tramos = this.estado.niveles.map((n, i) => {
                    const hasta = i < puntos.length - 1 ? `menos de ${porcentaje(puntos[i + 1])}` : '100%';
                    return `${nombreVisible(n)} de ${porcentaje(puntos[i])} a ${hasta}`;
                });
                return `Umbrales de asistencia: ${tramos.join(', ')}.`;
            },

            // ---------- Campo "Desde"
            // El campo es de texto y no type="number": el input numérico del navegador entrega vacío mientras se
            // escribe "80." (según la configuración regional) y se pierde lo escrito. Aquí "." y "," valen igual
            // como separador decimal: "80.5" queda como decimal y, al no ser entero, marcado como error.
            alEscribirDesde(nivel, campo) {
                let texto = campo.value.replace(',', '.').replace(/[^\d.]/g, ''); // solo dígitos y un separador
                const punto = texto.indexOf('.');
                if (punto !== -1) texto = texto.slice(0, punto + 1) + texto.slice(punto + 1).replace(/\./g, '');
                if (texto !== campo.value) campo.value = texto;
                nivel.desde = texto === '' || texto === '.' ? '' : Number(texto);
            },

            // Refleja `desde` en el campo, salvo que se esté escribiendo en él (para no pisar un "80." a medias).
            // Al salir del campo (`forzar`) se normaliza el texto.
            mostrarDesde(campo, valor, forzar = false) {
                if (!forzar && document.activeElement === campo) return;
                campo.value = Number.isFinite(valor) ? String(valor) : '';
            },

            // ---------- Reordenar niveles (arrastrar y soltar con SortableJS, con las flechas del teclado o con los botones
            // Subir / Bajar de las tarjetas mobile)
            // Los porcentajes ("desde") pertenecen a la POSICIÓN: se quedan donde están y el resto del nivel
            // (id, nombre, color, emite alerta, destinatarios) se mueve. Así los rangos siguen siendo válidos y
            // el primer nivel sigue empezando en 0.
            // TODO(backend): la gravedad de una alerta se decide por el orden de los umbrales, no por el nombre.
            moverNivel(desde, hasta) {
                const niveles = this.estado.niveles;
                if (desde === hasta || desde < 0 || hasta < 0 || desde >= niveles.length || hasta >= niveles.length) return false;
                const antes = this.resumenRangos();
                const porcentajes = niveles.map((n) => n.desde);
                niveles.splice(hasta, 0, niveles.splice(desde, 1)[0]);
                niveles.forEach((n, i) => { n.desde = porcentajes[i]; });
                this.resaltarCambios(antes);
                return true;
            },

            // Rango visible de cada nivel por id: sirve para detectar qué porcentajes cambian al reordenar
            resumenRangos() {
                return Object.fromEntries(
                    this.estado.niveles.map((n, i) => [n.id, { desde: n.desde, hasta: this.textoHasta(i) }]),
                );
            },

            // Resalta unos instantes los "Desde"/"Hasta" que cambiaron respecto de `antes` (un resumenRangos previo)
            resaltarCambios(antes) {
                const despues = this.resumenRangos();
                const resaltados = {};
                Object.keys(despues).forEach((id) => {
                    const cambio = {
                        desde: !antes[id] || antes[id].desde !== despues[id].desde,
                        hasta: !antes[id] || antes[id].hasta !== despues[id].hasta,
                    };
                    if (cambio.desde || cambio.hasta) resaltados[id] = cambio;
                });
                this.resaltados = resaltados;
                clearTimeout(temporizadorResaltado);
                temporizadorResaltado = setTimeout(() => { this.resaltados = {}; }, RESALTADO_MS);
            },

            // Flechas ↑/↓ sobre el asa de una fila (desktop): mueve el nivel, avisa la nueva posición y devuelve el foco
            moverConTeclado(i, delta) {
                const nivel = this.estado.niveles[i];
                if (!nivel || !this.moverNivel(i, i + delta)) return;
                this.anuncioOrden = `${nivel.nombre}: posición ${i + delta + 1} de ${this.estado.niveles.length}`;
                this.$nextTick(() => {
                    // x-for reubica el nodo (y el foco se pierde): se vuelve a enfocar el asa del mismo nivel
                    const asa = this.$root.querySelector(`.asa-orden[data-id="${nivel.id}"]`);
                    if (asa) asa.focus();
                });
            },

            // Botones Subir / Bajar de una tarjeta (mobile): alternativa sin arrastre ni pulsación larga (WCAG 2.5.7).
            // Mueve el nivel, avisa la nueva posición y devuelve el foco al mismo botón.
            moverConBoton(i, delta) {
                const nivel = this.estado.niveles[i];
                if (!nivel || !this.moverNivel(i, i + delta)) return;
                this.anuncioOrden = `${nivel.nombre}: posición ${i + delta + 1} de ${this.estado.niveles.length}`;
                this.$nextTick(() => {
                    // x-for reubica la tarjeta (y el foco se pierde): se enfoca de nuevo el mismo botón. Si la tarjeta llegó a un
                    // extremo, ese botón quedó deshabilitado: el foco pasa al contrario para poder seguir moviéndola.
                    const tarjeta = this.$root.querySelector(`li.nivel-tarjeta[data-id="${nivel.id}"]`);
                    if (!tarjeta) return;
                    const mismo = tarjeta.querySelector(`[data-mover="${delta < 0 ? 'subir' : 'bajar'}"]`);
                    const contrario = tarjeta.querySelector(`[data-mover="${delta < 0 ? 'bajar' : 'subir'}"]`);
                    (mismo && !mismo.disabled ? mismo : contrario).focus();
                });
            },

            // ---------- Teclado en los controles propios
            // Frecuencia (radiogroup): ←/↑ y →/↓ eligen el modo anterior o siguiente (con vuelta) y llevan el foco a él.
            // Solo el modo elegido entra en el orden de Tab (tabindex dinámico en el template).
            moverModo(evento, delta) {
                const grupo = evento.currentTarget.parentNode;
                const i = MODOS.findIndex((m) => m.valor === this.estado.frecuencia.modo);
                this.estado.frecuencia.modo = MODOS[(i + delta + MODOS.length) % MODOS.length].valor;
                this.$nextTick(() => {
                    const elegido = grupo.querySelector('[role="radio"][aria-checked="true"]');
                    if (elegido) elegido.focus();
                });
            },

            // Combobox (lista de opciones): ↑/↓ mueven el foco entre las opciones, Inicio/Fin van a los extremos.
            // El foco inicial al abrir y Esc los resuelve el propio template (combobox.html).
            navegarLista(evento) {
                const opciones = [...evento.currentTarget.querySelectorAll('[role="option"]')];
                if (!opciones.length) return;
                const i = opciones.indexOf(document.activeElement);
                const destinos = {
                    ArrowDown: opciones[Math.min(i + 1, opciones.length - 1)],
                    ArrowUp: opciones[Math.max(i - 1, 0)],
                    Home: opciones[0],
                    End: opciones[opciones.length - 1],
                };
                const destino = destinos[evento.key];
                if (!destino) return;
                evento.preventDefault();
                destino.focus();
            },

            // Activa el arrastre en una lista de niveles: `el` es el <tbody> (desktop) o el <ul> (mobile).
            //  desktop: se arrastra desde el asa de la fila, sin demora.
            //  mobile:  pulsación larga (750 ms) para no pisar el scroll; los controles de la tarjeta no la inician.
            iniciarOrden(el, modo) {
                if (typeof Sortable === 'undefined') {
                    console.warn('SortableJS no cargó: no se pueden reordenar los niveles.');
                    return;
                }
                const sinMovimiento = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
                // Mobile: feedback de "presionada" mientras dura la espera (Sortable recién marca la tarjeta al terminar)
                const liberarPresion = modo === 'mobile' ? this.iniciarPresion(el) : () => {};
                const comun = {
                    draggable: '[data-nivel]',
                    animation: sinMovimiento ? 0 : 180,
                    ghostClass: 'nivel-fantasma', // hueco donde caería
                    chosenClass: 'nivel-elegido', // agarrado (la tarjeta se agranda)
                    dragClass: 'nivel-arrastre', // el clon que sigue al dedo (solo touch)
                    scroll: true,
                    scrollSensitivity: 90, // zona de autoscroll junto a los bordes, más amplia por el navbar inferior
                    forceAutoScrollFallback: true,
                    onChoose: () => {
                        liberarPresion(); // ya está agarrada: desde aquí el borde azul lo da `nivel-elegido`
                        if (modo === 'mobile' && navigator.vibrate) navigator.vibrate(12);
                    },
                    onStart: () => {
                        this.arrastrando = true;
                        // En touch Sortable arrastra un clon del nivel, que queda fuera del x-for (sin `nivel` ni `i`):
                        // Alpine no debe inicializarlo.
                        if (Sortable.ghost) Sortable.ghost.setAttribute('x-ignore', '');
                    },
                    onEnd: (evt) => this.terminarArrastre(evt),
                };
                new Sortable(el, modo === 'desktop'
                    ? { ...comun, handle: '.asa-orden' }
                    : {
                        ...comun,
                        delay: ORDEN_ESPERA_MS,
                        delayOnTouchOnly: true,
                        touchStartThreshold: ORDEN_TOLERANCIA_PX, // si el dedo se mueve antes, es scroll y no arrastre
                        filter: CONTROLES_TARJETA,
                        preventOnFilter: false, // los controles siguen funcionando con un toque
                    });
            },

            // Borde azul de "me están presionando" en las tarjetas mobile, durante la espera de la pulsación larga.
            // Se pone PRESION_RETARDO_MS después de tocar una tarjeta (no un control) y se quita al levantar el dedo,
            // al empezar un scroll (el navegador cancela el toque), al mover el dedo más allá de la tolerancia de
            // Sortable o al agarrarse la tarjeta (la función que devuelve, que llama onChoose). Solo con dedo.
            iniciarPresion(lista) {
                let tarjeta = null;
                let origen = null;
                let temporizador = null;
                // Misma tolerancia que usa Sortable (touchStartThreshold, ajustada por la densidad de pantalla): si el
                // dedo se movió tanto, Sortable cancela la pulsación larga y el borde no debe quedarse.
                const tolerancia = Math.floor(ORDEN_TOLERANCIA_PX / (window.devicePixelRatio || 1));
                const soltar = () => {
                    clearTimeout(temporizador);
                    temporizador = null;
                    if (tarjeta) tarjeta.classList.remove('nivel-presionado');
                    tarjeta = null;
                    origen = null;
                };
                lista.addEventListener('pointerdown', (evento) => {
                    soltar();
                    if (evento.pointerType !== 'touch' || !evento.isPrimary) return;
                    if (evento.target.closest(CONTROLES_TARJETA)) return;
                    const fila = evento.target.closest('[data-nivel]');
                    if (!fila || fila.parentNode !== lista) return;
                    tarjeta = fila;
                    origen = { x: evento.clientX, y: evento.clientY };
                    temporizador = setTimeout(() => { if (tarjeta) tarjeta.classList.add('nivel-presionado'); }, PRESION_RETARDO_MS);
                });
                lista.addEventListener('pointermove', (evento) => {
                    if (!origen || !evento.isPrimary) return;
                    if (Math.max(Math.abs(evento.clientX - origen.x), Math.abs(evento.clientY - origen.y)) >= tolerancia) soltar();
                });
                // Al soltar o cancelarse el toque (el navegador empieza un scroll) el evento puede no llegar a la lista
                // (si el nodo se reubicó), por eso se escucha en el documento
                document.addEventListener('pointerup', soltar, true);
                document.addEventListener('pointercancel', soltar, true);
                return soltar;
            },

            // Al soltar: Sortable ya movió el nodo. Se devuelve a su sitio (x-for conoce el orden anterior y es
            // quien reubica las filas cuando cambia el estado) y se aplica el movimiento al estado.
            terminarArrastre(evt) {
                this.arrastrando = false;
                const { item, from, oldDraggableIndex: viejo, newDraggableIndex: nuevo } = evt;
                if (!Number.isInteger(viejo) || !Number.isInteger(nuevo) || viejo === nuevo) return;
                const filas = [...from.querySelectorAll(':scope > [data-nivel]')].filter((fila) => fila !== item);
                from.insertBefore(item, filas[viejo] || null);
                const nivel = this.estado.niveles[viejo];
                if (this.moverNivel(viejo, nuevo)) {
                    this.anuncioOrden = `${nivel.nombre}: posición ${nuevo + 1} de ${this.estado.niveles.length}`;
                }
            },

            // ---------- Menús
            // Un único menú (components/configuracion/menus.html) sirve a todos los botones de la página:
            //   notificar:   "+" de "Notificar a" de un nivel (roles y funcionarios)
            //   color:       cuadro de color de un nivel (familia de la paleta)
            //   rol | funcionario | correo:  "+" de cada grupo de Destinatarios (configuración general)
            // Desktop: popover bajo el botón, con flecha. Mobile: hoja inferior. Se cierra con la X, "Listo",
            // Esc o tocando fuera. Todo cambia el estado al instante; solo "Guardar" de la barra persiste.

            // Qué menú abre el "+" de un grupo de Destinatarios ('roles' | 'funcionarios' | 'correos')
            menuDeGrupo(clave) {
                return MENU_POR_GRUPO[clave];
            },

            abrirMenu(tipo, ancla, nivelId = null) {
                anclaMenu = ancla;
                this.busquedaFuncionario = '';
                this.correoNuevo = '';
                this.errorCorreo = '';
                this.menu = { abierto: true, tipo, nivelId, lado: 'abajo' };
                this.bloquearScroll(true);
                this.refrescarIconos();
                this.$nextTick(() => { this.reubicarMenu(); this.enfocarMenu(); });
            },

            // `devolverFoco`: false cuando el cierre no viene del usuario (ej. empieza un arrastre)
            cerrarMenu(devolverFoco = true) {
                if (!this.menu.abierto) return;
                this.menu.abierto = false;
                this.bloquearScroll(false);
                const ancla = anclaMenu;
                anclaMenu = null;
                if (devolverFoco && ancla && ancla.isConnected) ancla.focus();
            },

            // En mobile la hoja bloquea el scroll de la página; en desktop el popover sigue al botón al hacer scroll
            bloquearScroll(activo) {
                const mobile = !window.matchMedia('(min-width: 1024px)').matches;
                document.body.classList.toggle('overflow-hidden', activo && mobile);
            },

            // Ubica el popover en desktop como una burbuja de diálogo junto al botón que lo abrió, con la flecha
            // apuntándole: debajo del botón si cabe; si no, encima (flecha hacia abajo); si no cabe en ninguno de los
            // dos lados, en el de más espacio con el contenido haciendo scroll. Siempre queda dentro de la ventana.
            // Es `position: fixed`: las coordenadas son de la ventana y se escriben directo en el elemento (no dependen
            // de ningún contenedor ni de clases de Tailwind). En mobile no se usa: la hoja va fija abajo y se limpian
            // los estilos de desktop.
            // `conservarLado`: al hacer scroll o al moverse el botón solo se siguen las coordenadas, sin volver a
            // elegir el lado (para que la burbuja no salte de arriba a abajo mientras se desplaza la página).
            reubicarMenu(conservarLado = false) {
                const panel = this.$refs.panelMenu;
                if (!this.menu.abierto || !panel || !anclaMenu) return;
                if (!anclaMenu.isConnected) { this.cerrarMenu(false); return; }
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

                // Horizontal: la flecha cae sobre el centro del botón; si no hay espacio, se corre el popover y la flecha
                // sigue apuntando al botón (sin llegar a las esquinas redondeadas)
                const ancho = panel.offsetWidth;
                const centro = ancla.left + ancla.width / 2;
                const maxIzquierda = Math.max(MENU_MARGEN, ventana.clientWidth - ancho - MENU_MARGEN);
                const izquierda = Math.min(Math.max(centro - (MENU_DESFASE_FLECHA[this.menu.tipo] || 52), MENU_MARGEN), maxIzquierda);
                const flecha = Math.min(Math.max(centro - izquierda, 20), Math.max(20, ancho - 20));
                estilo.setProperty('left', `${Math.round(izquierda)}px`);
                estilo.setProperty('--menu-flecha', `${Math.round(flecha)}px`);
                // Vertical: abajo se fija el borde superior bajo el botón; arriba, el inferior sobre el botón (así, si el
                // contenido cambia de alto —ej. al filtrar funcionarios— la burbuja sigue pegada al botón)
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

            // Al abrir, el foco va al primer control del contenido (no a la X). Excepción: en mobile, si ese control
            // es un campo de texto que no es el del correo (el buscador de funcionarios), el foco va al panel para que
            // el teclado no tape la hoja apenas se abre.
            enfocarMenu() {
                const panel = this.$refs.panelMenu;
                if (!panel) return;
                const cuerpo = panel.querySelector('[data-cuerpo-menu]');
                const destino = (cuerpo && enfocables(cuerpo)[0]) || enfocables(panel)[0];
                if (!destino) return;
                const mobile = !window.matchMedia('(min-width: 1024px)').matches;
                const campoTexto = destino.tagName === 'INPUT' && destino.type === 'text';
                if (mobile && campoTexto && this.menu.tipo !== 'correo') panel.focus();
                else destino.focus();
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

            // Nivel al que pertenece el menú abierto (color y "Notificar a")
            get nivelMenu() {
                return this.estado.niveles.find((n) => n.id === this.menu.nivelId) || null;
            },

            get tituloMenu() {
                return { notificar: 'Notificar a', color: 'Color del nivel', rol: 'Destinatarios', funcionario: 'Destinatarios', correo: 'Destinatarios' }[this.menu.tipo] || '';
            },

            get subtituloMenu() {
                const nivel = this.nivelMenu;
                switch (this.menu.tipo) {
                    case 'notificar': return nivel ? `Nivel ${nombreVisible(nivel)} · selecciona destinatarios` : '';
                    case 'rol': return 'Reportes de alerta · selecciona roles';
                    case 'funcionario': return 'Reportes de alerta · selecciona funcionarios';
                    case 'correo': return 'Reportes de alerta · agrega un correo externo';
                    default: return '';
                }
            },

            // -- Color de un nivel: se elige la familia; los 6 tonos de la paleta son solo vista informativa
            get colorMenu() {
                return this.nivelMenu ? this.nivelMenu.color : '';
            },

            elegirColor(familia) {
                if (this.nivelMenu && FAMILIAS_COLOR.includes(familia)) this.nivelMenu.color = familia;
            },

            // -- Destinatarios: "Notificar a" (roles y funcionarios del nivel) y los "+" de Destinatarios usan lo mismo.
            // `destinoMenu` es el objeto con las listas de ids que el menú modifica.
            // El backend solo guarda "Notificar a" por rol: los funcionarios por nivel y los destinatarios generales
            // están apagados con SOPORTE (sus controles no se muestran).
            get destinoMenu() {
                switch (this.menu.tipo) {
                    case 'notificar': return this.nivelMenu ? this.nivelMenu.notificar : null;
                    case 'rol':
                    case 'funcionario': return this.estado.destinatarios;
                    default: return null;
                }
            },

            estaSeleccionado(clave, id) {
                const destino = this.destinoMenu;
                return !!destino && destino[clave].includes(id);
            },

            // Marca o desmarca un rol o un funcionario ('roles' | 'funcionarios'); el menú sigue abierto
            alternarDestinatario(clave, id) {
                const destino = this.destinoMenu;
                if (!destino) return;
                const lista = destino[clave];
                destino[clave] = lista.includes(id) ? lista.filter((v) => v !== id) : [...lista, id];
            },

            // Funcionarios del catálogo que coinciden con la búsqueda (nombre o cargo, sin tildes ni mayúsculas)
            get funcionariosMenu() {
                const consulta = normalizar(this.busquedaFuncionario);
                return this.catalogo.funcionarios.filter((f) => !consulta || normalizar(`${f.nombre} ${f.cargo || ''}`).includes(consulta));
            },

            // Cuántos destinatarios hay marcados en el menú abierto (el pie lo muestra)
            get cantidadSeleccionados() {
                const destino = this.destinoMenu;
                if (!destino) return 0;
                return (CLAVES_MENU[this.menu.tipo] || []).reduce((total, clave) => total + destino[clave].length, 0);
            },

            get textoSeleccionados() {
                const n = this.cantidadSeleccionados;
                const [singular, plural] = { notificar: ['destinatario', 'destinatarios'], rol: ['rol', 'roles'], funcionario: ['funcionario', 'funcionarios'] }[this.menu.tipo] || ['', ''];
                if (n === 0) return `Sin ${plural} seleccionados`;
                return n === 1 ? `1 ${singular} seleccionado` : `${n} ${plural} seleccionados`;
            },

            // -- Correos externos: el correo se guarda en minúsculas; sin duplicados
            agregarCorreo() {
                const correo = this.correoNuevo.trim().toLowerCase();
                this.errorCorreo = '';
                if (!correo) {
                    this.errorCorreo = 'Escribe un correo.';
                } else if (correo.length > CORREO_MAX || !CORREO_VALIDO.test(correo)) {
                    this.errorCorreo = 'Ingresa un correo válido, por ejemplo nombre@dominio.cl.';
                } else if (this.estado.destinatarios.correos.some((c) => c.toLowerCase() === correo)) {
                    this.errorCorreo = 'Ese correo ya está en la lista.';
                } else {
                    this.estado.destinatarios.correos.push(correo);
                    this.cerrarMenu();
                }
            },

            // ---------- "Notificar a" de cada nivel (el menú para agregar está en la sección Menús)
            // Chips de un grupo ('roles' | 'funcionarios') del nivel, como [{ valor, texto }]
            itemsNotificar(nivel, clave) {
                const catalogo = this.catalogo[clave];
                return nivel.notificar[clave].map((id) => ({
                    valor: id,
                    texto: (catalogo.find((x) => x.id === id) || {}).nombre ?? 'Desconocido',
                }));
            },

            quitarNotificado(nivel, clave, valor) {
                nivel.notificar[clave] = nivel.notificar[clave].filter((v) => v !== valor);
            },
        };
    });
});