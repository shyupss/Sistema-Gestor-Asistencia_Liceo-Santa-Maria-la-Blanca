# Sistema de Gestión de Asistencia y Alertas Tempranas

Liceo Santa María la Blanca. Guía para instalar el sistema en un servidor y dejarlo funcionando.

## 1. Qué se necesita

- Un servidor externo contratado (VPS o nube) con Linux, una IP pública fija y acceso de administrador. Como referencia,
  2 CPU, 4 GB de memoria y 40 GB de disco.
- En ese servidor, [Docker](https://docs.docker.com/engine/install/) con Docker Compose v2 (`docker compose version`).
- Los puertos **80 y 443** abiertos a internet, en el servidor y en el panel del proveedor.
- Una dirección web para el sistema que apunte al servidor (ver «Dirección web» en la sección 2).
- Los datos de Google que se entregan con el sistema (`GOOGLE_OAUTH_CLIENT_ID` y `GOOGLE_OAUTH_CLIENT_SECRET`).

## 2. HTTPS y dominio

Al sistema se entra con una cuenta de Google, y **sin HTTPS el inicio de sesión no funciona**: Google solo devuelve a la
persona a una dirección `https://` con dominio, y el sistema guarda la sesión solo en conexiones seguras. No sirve entrar
por la IP del servidor ni por `http://`.

El HTTPS viene incluido: el sistema trae Caddy, que obtiene y renueva el certificado solo. Únicamente necesita que el
dominio ya apunte al servidor y que los puertos 80 y 443 estén abiertos.

### Dirección web

El sistema necesita un dominio, pero no tiene que ser el del liceo:

- **Lo deseable: un subdominio de `lsmb.cl`**, como `asistencia.lsmb.cl`. Es fácil de reconocer para los funcionarios y
  no requiere comprar otro dominio. Hace falta acceso al panel donde se administra `lsmb.cl` (la cuenta
  `asistencia@lsmb.cl` no da ese acceso), o pedirle el cambio a quien lo administra.
- **La alternativa: otro dominio**, comprado solo para el sistema. Funciona igual.

En ambos casos, en el panel DNS del dominio se agrega un registro con la IP pública del servidor:

| Tipo | Nombre | Valor |
|---|---|---|
| A | `asistencia` | La IP pública del servidor (por ejemplo `203.0.113.25`) |

El cambio puede tardar desde minutos hasta algunas horas. Conviene hacerlo antes de instalar, porque sin él no se obtiene
el certificado HTTPS.

### Autorizar el dominio en Google (una sola vez)

Google solo permite iniciar sesión desde direcciones autorizadas. **Hasta hacer este paso nadie puede entrar**, y hay
que repetirlo si algún día cambia el dominio:

1. Entra a <https://console.cloud.google.com/apis/credentials> con la cuenta `asistencia@lsmb.cl`.
2. Arriba, selecciona el proyecto del sistema de asistencia.
3. En «ID de clientes de OAuth 2.0», abre el cliente cuyo ID es el `GOOGLE_OAUTH_CLIENT_ID` del `.env`.
4. En «URI de redireccionamiento autorizados», agrega esta dirección con tu dominio, exactamente así y con la barra
   final:

   ```
   https://TU-DOMINIO/oauth/google/callback/
   ```

5. Guarda. Google puede tardar unos minutos en aplicar el cambio.

## 3. Instalación

En la carpeta del sistema:

1. Copia `.env.example` con el nombre `.env`.
2. Completa la parte «Obligatorio» del `.env`: `DOMINIO`, `SECRET_KEY`, `POSTGRES_PASSWORD` y los dos datos de Google.
3. Inicia el sistema (la primera vez tarda varios minutos):

```
docker compose up -d --build
```

4. Revisa que `web`, `db`, `redis`, `worker`, `beat` y `caddy` estén en marcha:

```
docker compose ps
```

5. Entra a `https://TU-DOMINIO` con la cuenta `asistencia@lsmb.cl` (o la que pusiste en `ADMIN_SISTEMA_EMAIL`).

El sistema parte con esa cuenta de administración, los niveles de asistencia, el período del año actual y sus 12 cursos
(I a IV medio, A a C). No trae estudiantes ni funcionarios.

## 4. Primera configuración

En **Administración**, en este orden:

1. **Personal:** sube la planilla Excel del personal. Necesita las columnas Doc Run, Doc DV, Nombre, Paterno, Función y
   Correo. Muestra un informe antes de guardar y crea las cuentas. Cada persona entra con el correo de Google que
   aparece en la planilla.
2. **Cursos:** edita cada curso y elige su **profesor jefe**. Es lo que define qué ve cada profesor: solo los
   estudiantes, la asistencia, las justificaciones, los reportes y las alertas de su curso. Sin curso asignado, no ve
   ningún estudiante.
3. **Carga de Datos:** sube la planilla de matrículas y después la de asistencia.
4. **Accesos:** revisa quién puede entrar y con qué permisos.

En **Alertas → Configuración** se definen los niveles, la meta y cuándo se envían los correos. De fábrica, el envío está
activo y es **semanal, los viernes**.

## 5. Correos de alertas

Sin `EMAIL_HOST` no se envía ningún correo. **Al completar los datos de correo, las alertas empiezan a llegar a los
funcionarios** en el próximo envío. Para probar antes sin molestar a nadie, pon tu correo en
`NOTIFICACIONES_DESTINO_PRUEBA`: todo llega solo ahí. Cuando esté listo, déjalo vacío.

Después de cambiar el `.env`, aplica los cambios con:

```
docker compose up -d
```

## 6. Respaldo

Conviene respaldar cada semana, y siempre antes de actualizar. Guarda los archivos fuera del servidor.

```
docker compose exec db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/respaldo.dump'
docker compose cp db:/tmp/respaldo.dump ./respaldo.dump
docker compose cp web:/app/media ./respaldo-archivos
```

Para recuperar la base de datos (**reemplaza los datos actuales**):

```
docker compose stop web worker beat
docker compose cp ./respaldo.dump db:/tmp/respaldo.dump
docker compose exec db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists /tmp/respaldo.dump'
docker compose up -d
```

## 7. Uso diario

| Para | Comando |
|---|---|
| Detener el sistema, conservando los datos | `docker compose down` |
| Volver a iniciarlo | `docker compose up -d` |
| Ver los mensajes del sistema | `docker compose logs -f web` |
| Actualizar, tras reemplazar los archivos (menos el `.env`) | `docker compose up -d --build` |

**No uses `docker compose down -v`: la opción `-v` borra la base de datos y los archivos.**

## 8. Problemas frecuentes

| Qué pasa | Qué revisar |
|---|---|
| `Falta … en el archivo .env` al iniciar | Falta completar ese valor en el `.env`. |
| Página «Bad Request (400)» | Se está entrando por otra dirección. Debe ser la de `DOMINIO`. |
| Google muestra `redirect_uri_mismatch` | La dirección de retorno no está autorizada en Google tal como aparece en la sección 2. |
| «El inicio de sesión no está disponible» | Faltan los datos de Google en el `.env`. |
| Vuelve al inicio de sesión una y otra vez, o «CSRF» | Se entró por `http://`. Usa la dirección con `https://`. |
| Google acepta la cuenta, pero el sistema no deja entrar | Ese correo no tiene una cuenta activa: revísalo en Administración → Accesos. |
| El navegador avisa que el certificado no es válido | El dominio aún no apunta al servidor, o los puertos 80 y 443 están cerrados. Mira `docker compose logs caddy`. |
| `password authentication failed` tras cambiar la contraseña | `POSTGRES_PASSWORD` solo se aplica la primera vez. Vuelve a poner la anterior. |
| No llegan correos | Revisa `EMAIL_HOST`, que el envío esté activo en Alertas → Configuración y `docker compose logs worker`. |

## 9. Opcional: usar otro proxy en vez de Caddy

Solo si quien instala prefiere nginx u otro. Deja `COMPOSE_PROFILES=` vacío en el `.env`: Caddy no se inicia y el sistema
queda en `http://127.0.0.1:8000`, visible solo dentro del servidor. El proxy debe tener el certificado y enviar el
dominio y el protocolo originales. En nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_read_timeout 120s;
    client_max_body_size 50m;
}
```
