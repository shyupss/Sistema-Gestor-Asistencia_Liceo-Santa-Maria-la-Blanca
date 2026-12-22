"""Carga del personal desde el navegador: leer el Excel subido y llevar las filas del informe a la confirmación.

El administrador sube la planilla, ve el informe de `crear_accesos` (sin guardar nada) y confirma. Entre esos dos
pasos el servidor no guarda ni el archivo ni las filas: las filas viajan en el propio formulario, firmadas con la
clave del sistema (`django.core.signing`), ligadas al usuario que subió el archivo y con vigencia corta. Así no
quedan datos personales almacenados mientras alguien decide, y nadie puede cambiar las filas entre el informe y la
confirmación.
"""
from io import BytesIO

from django.core import signing

from .accesos import AccesosError, FilaPersonal, leer_planilla

SAL = "administracion.personal.v1"
VIGENCIA_SEGUNDOS = 30 * 60
MAX_BYTES = 5 * 1024 * 1024
MAX_FILAS = 1000
CAMPOS = ("numero", "run", "dv", "nombre", "paterno", "materno", "funcion", "correo")

TOKEN_INVALIDO = "Los datos del informe no son válidos. Vuelve a subir el archivo."


def leer_subida(archivo):
    """Filas de la planilla subida (.xlsx). Falla con `AccesosError` y un mensaje que se puede mostrar tal cual."""
    nombre = (getattr(archivo, "name", "") or "").lower()
    if not nombre.endswith(".xlsx"):
        raise AccesosError("El archivo debe ser un Excel con extensión .xlsx.")
    if archivo.size > MAX_BYTES:
        raise AccesosError(f"El archivo pesa más de {MAX_BYTES // (1024 * 1024)} MB.")
    filas = leer_planilla(BytesIO(archivo.read()))
    if not filas:
        raise AccesosError("La planilla no tiene filas con datos.")
    if len(filas) > MAX_FILAS:
        raise AccesosError(f"La planilla tiene más de {MAX_FILAS} filas.")
    return filas


def _valor(celda):
    """Lo que sobrevive a JSON tal cual (texto, números, vacío); cualquier otra cosa, como texto."""
    if celda is None or isinstance(celda, (str, int, float)):
        return celda
    return str(celda)


def empaquetar(filas, usuario_id):
    """Texto firmado con las filas, para llevarlo en el formulario de confirmación."""
    datos = {"u": usuario_id, "filas": [[_valor(getattr(fila, campo)) for campo in CAMPOS] for fila in filas]}
    return signing.dumps(datos, salt=SAL, compress=True)


def desempaquetar(token, usuario_id):
    """Las filas del informe, o `AccesosError` si el texto está alterado, venció o es de otro usuario."""
    try:
        datos = signing.loads(token or "", salt=SAL, max_age=VIGENCIA_SEGUNDOS)
    except signing.SignatureExpired as exc:
        raise AccesosError(
            f"El informe venció (pasaron más de {VIGENCIA_SEGUNDOS // 60} minutos). Vuelve a subir el archivo."
        ) from exc
    except signing.BadSignature as exc:
        raise AccesosError(TOKEN_INVALIDO) from exc
    try:
        if datos["u"] != usuario_id:
            raise AccesosError(TOKEN_INVALIDO)
        return [FilaPersonal(*fila) for fila in datos["filas"]]
    except (KeyError, TypeError) as exc:
        raise AccesosError(TOKEN_INVALIDO) from exc
