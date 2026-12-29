import re
from datetime import date
from io import BytesIO

from django.contrib import messages
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from academico.services.periodos import asegurar_periodo, crear_cursos_base, motivos_para_conservar_curso
from academico.models import (
    Alumno,
    AlumnoApoderado,
    Apoderado,
    Curso,
    EstadoMatricula,
    Matricula,
    PeriodoAcademico,
)
from celery.exceptions import CeleryError
from kombu.exceptions import OperationalError
from redis.exceptions import RedisError
from alertas.models import Cargo, Funcionario

from .services import accesos as servicio_accesos
from .services import ambiente_prueba as servicio_ambiente_prueba
from .services import personal_web
from .services.accesos import AccesosError
from .services.carga_archivos import (
    ArchivoCargaError,
    REQUIRED_HEADER_LABELS,
    limpiar_datos_cargas,
    validar_archivo_carga,
)
from .models import CargaDatos
from alertas.services.identidad import funcionario_actual
from .permisos import puede_gestionar_accesos, requiere_cargar_datos
from academico.constantes import ESTADO_MATRICULA_VIGENTE, ESTADOS_MATRICULA
from .tasks import procesar_carga_datos

from .forms_cuentas import FuncionarioConCuentaForm, FuncionarioEdicionForm
from .services.cuentas import CuentaError
from .forms import (
    AlumnoApoderadoForm,
    AlumnoForm,
    ApoderadoForm,
    CargoForm,
    CursoForm,
    EliminarAlumnosForm,
    FuncionarioForm,
    MatriculaForm,
    PeriodoForm,
)


def _indices_apoderados(post_data):
    indices = []
    for key in post_data:
        if not key.startswith("apoderado_"):
            continue
        if key.endswith("-rut"):
            suffix_length = len("-rut")
        elif key.endswith("_rut"):
            suffix_length = len("_rut")
        else:
            continue
        try:
            indices.append(int(key[len("apoderado_"):-suffix_length]))
        except ValueError:
            continue
    return sorted(set(indices))


def _guardar_apoderado(form, existing_id=None):
    if existing_id:
        apoderado = get_object_or_404(Apoderado, pk=existing_id)
    else:
        apoderado, _ = Apoderado.objects.get_or_create(
            rut=form.cleaned_data["rut"],
        )
    apoderado.nombre = form.cleaned_data["nombre"]
    apoderado.telefono = form.cleaned_data.get("telefono")
    apoderado.email = form.cleaned_data.get("email")
    apoderado.save()
    return apoderado


def _clave_orden_natural(texto):
    return [
        int(fragmento) if fragmento.isdigit() else fragmento.casefold()
        for fragmento in re.split(r"(\d+)", texto or "")
    ]


# ─────────────────────────── Página principal ────────────────────────────────

@requiere_cargar_datos
def pagina_administracion(request):
    fecha_actual = timezone.now()
    anio_actual = fecha_actual.year

    tipo_confirmacion = request.POST.get("confirmar_carga")
    if request.method == "POST" and tipo_confirmacion in {"matriculas", "asistencia"}:
        clave_sesion = f"carga_{tipo_confirmacion}_pendiente"
        carga_pendiente = request.session.pop(clave_sesion, None)
        if not carga_pendiente:
            messages.error(request, "La carga pendiente expiró. Vuelve a seleccionar el archivo.")
            return redirect("administracion")
        if isinstance(carga_pendiente, dict):
            registros_pendientes = carga_pendiente.get("registros", [])
            archivo_nombre = carga_pendiente.get("nombre", "")
        else:
            registros_pendientes = carga_pendiente
            archivo_nombre = ""
        tipo = "Matrículas" if tipo_confirmacion == "matriculas" else "Asistencia"
        carga = CargaDatos.objects.create(
            tipo=tipo,
            registros=registros_pendientes,
            archivo_nombre=archivo_nombre,
            total=len(registros_pendientes),
        )
        try:
            tarea = procesar_carga_datos.delay(str(carga.id))
        except (CeleryError, OperationalError, RedisError) as exc:
            carga.estado = "error"
            carga.error = "No se pudo iniciar el procesamiento en segundo plano."
            carga.save(update_fields=["estado", "error", "actualizado_en"])
            return render(
                request,
                "administracion/carga_datos.html",
                {
                    "page_title": "Revisar carga de datos",
                    "fecha_actual": fecha_actual,
                    "carga_error": carga.error,
                },
            )
        return render(
            request,
            "administracion/carga_datos.html",
            {
                "page_title": "Procesando carga",
                "fecha_actual": fecha_actual,
                "procesando_carga": True,
                "carga_id": carga.id,
                "tipo_carga": tipo,
                "tarea_id": tarea.id,
            },
        )

    # Garantizar que al menos exista el período del año actual (nace con los 12 cursos base)
    asegurar_periodo(anio_actual)

    matriculas = list(
        Matricula.objects.filter(fecha_termino__isnull=True)
        .select_related(
            "alumno",
            "curso",
            "curso__periodo",
            "estado_matricula",
        )
    )
    matriculas.sort(key=lambda matricula: _clave_orden_natural(matricula.alumno.nombre))

    cursos = (
        Curso.objects.select_related("periodo", "profesor_jefe")
        .annotate(total_matriculas=Count("matriculas"))
        .order_by("-periodo__anio", "nivel", "grupo")
    )

    funcionarios = (
        Funcionario.objects.select_related("cargo")
        .order_by("nombre")
    )

    cargos = Cargo.objects.select_related("rol_por_defecto").order_by("nombre")
    periodos = PeriodoAcademico.objects.order_by("-anio")

    carga_archivo = None
    carga_error = None
    tipo_carga = request.POST.get("tipo", "Asistencia")
    if request.method == "POST":
        try:
            carga_archivo = validar_archivo_carga(request.FILES.get("archivo"), tipo_carga)
        except ArchivoCargaError as exc:
            carga_error = str(exc)
        else:
            if carga_archivo.get("errores"):
                return render(
                    request,
                    "administracion/carga_datos.html",
                    {
                        "page_title": "Revisar carga de datos",
                        "fecha_actual": fecha_actual,
                        "carga_archivo": carga_archivo,
                        "carga_error": "El archivo contiene errores y no se puede confirmar todavía.",
                    },
                )

            if tipo_carga in {"Matrículas", "Asistencia"}:
                clave_sesion = (
                    "carga_matriculas_pendiente"
                    if tipo_carga == "Matrículas"
                    else "carga_asistencia_pendiente"
                )
                request.session[clave_sesion] = {
                    "registros": carga_archivo.get("registros", []),
                    "nombre": carga_archivo.get("nombre", ""),
                }
            return render(
                request,
                "administracion/carga_datos.html",
                {
                    "page_title": "Revisar carga de datos",
                    "fecha_actual": fecha_actual,
                    "carga_archivo": carga_archivo,
                },
            )

    return render(
        request,
        "administracion/base.html",
        {
            "page_title": "Administración",
            "fecha_actual": fecha_actual,
            "matriculas": matriculas,
            "cursos": cursos,
            "funcionarios": funcionarios,
            "cargos": cargos,
            "periodos": periodos,
            "carga_archivo": carga_archivo,
            "carga_error": carga_error,
            "tipo_carga": tipo_carga,
            "cabeceras_carga": REQUIRED_HEADER_LABELS,
            "permitir_ambiente_prueba": settings.PERMITIR_AMBIENTE_PRUEBA,
            "puede_gestionar_accesos": puede_gestionar_accesos(funcionario_actual(request)),
        },
    )


@requiere_cargar_datos
def descargar_plantilla_carga(request, tipo):
    """Genera una plantilla XLSX con las columnas aceptadas por la carga masiva."""
    configuraciones = {
        "matriculas": (
            "Matrículas",
            [
                "RUT",
                "Nombre",
                "Curso",
                "Fecha matrícula",
                "RUT apoderado",
                "Apoderado",
                "Teléfono apoderado",
                "Email apoderado",
                "Tipo relación",
            ],
            ["12.345.678-9", "Nombre Apellido", "1º A", "01/03/2026",
             "98.765.432-1", "Nombre Apoderado", "+56 9 1234 5678",
             "apoderado@ejemplo.cl", "Apoderado"],
        ),
        "asistencia": (
            "Asistencia",
            ["RUT", "Nombre", "2026-03-02", "2026-03-03"],
            ["12.345.678-9", "Nombre Apellido", "P", "A"],
        ),
        "personal": (
            "Personal",
            ["RUN", "DV", "Nombre", "Paterno", "Materno", "Función", "Correo"],
            ["12345678", "5", "Nombre", "Apellido", "Apellido", "Docente", "nombre.apellido@lsmb.cl"],
        ),
    }
    # Columnas marcadas como obligatorias en los comentarios de la planilla (asistencia no lleva comentarios).
    obligatorias = {
        "matriculas": {"RUT", "Nombre", "Curso", "Fecha matrícula", "RUT apoderado", "Apoderado"},
        "personal": {"RUN", "DV", "Nombre", "Paterno", "Función", "Correo"},
    }
    try:
        nombre, encabezados, ejemplo = configuraciones[tipo]
    except KeyError:
        return JsonResponse({"error": "Tipo de plantilla inválido."}, status=404)

    from openpyxl import Workbook

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = nombre
    worksheet.append(encabezados)
    worksheet.append(ejemplo)
    worksheet.freeze_panes = "A2"
    if tipo in obligatorias:
        from openpyxl.comments import Comment

        for cell in worksheet[1]:
            if cell.value in obligatorias[tipo]:
                cell.comment = Comment("Campo obligatorio.", "Sistema")
            else:
                cell.comment = Comment("Campo opcional.", "Sistema")
    for column in worksheet.columns:
        width = max(len(str(cell.value or "")) for cell in column) + 2
        worksheet.column_dimensions[column[0].column_letter].width = min(width, 30)

    output = BytesIO()
    workbook.save(output)
    response = HttpResponse(
        output.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="plantilla_{tipo}.xlsx"'
    return response


@requiere_cargar_datos
def estado_carga_datos(request, carga_id):
    carga = get_object_or_404(CargaDatos, pk=carga_id)
    if carga.estado == "error":
        return JsonResponse({
            "estado": "error",
            "percent": 0,
            "error": carga.error,
        })
    if carga.estado == "completada":
        return JsonResponse({
            "estado": "completada",
            "percent": 100,
            "redirect_url": f"/administracion/cargas/{carga.id}/resultado/",
        })
    from celery.result import AsyncResult

    tarea_id = request.GET.get("tarea")
    if tarea_id:
        estado = AsyncResult(tarea_id)
        info = estado.info if isinstance(estado.info, dict) else {}
        return JsonResponse({
            "estado": "procesando",
            "percent": info.get("percent", carga.progreso_porcentaje),
            "current": info.get("current", carga.progreso_actual),
            "total": info.get("total", carga.total),
            "phase": info.get("phase", carga.etapa),
            "message": info.get("message", carga.mensaje_progreso),
        })
    return JsonResponse({
        "estado": "procesando",
        "percent": carga.progreso_porcentaje,
        "current": carga.progreso_actual,
        "total": carga.total,
        "phase": carga.etapa,
        "message": carga.mensaje_progreso,
    })


@requiere_cargar_datos
def resultado_carga_datos(request, carga_id):
    carga = get_object_or_404(CargaDatos, pk=carga_id)
    if carga.estado == "completada":
        periodos_asistencia = []
        if carga.tipo == "Asistencia":
            meses = (
                "enero", "febrero", "marzo", "abril", "mayo", "junio",
                "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
            )
            periodos = set()
            for registro in carga.registros:
                try:
                    fecha = date.fromisoformat(registro["fecha"])
                except (KeyError, TypeError, ValueError):
                    continue
                periodos.add((fecha.year, fecha.month))
            periodos_asistencia = [
                f"{meses[mes - 1]} {anio}"
                for anio, mes in sorted(periodos)
            ]
        return render(
            request,
            "administracion/carga_datos.html",
            {
                "page_title": "Carga completada",
                "fecha_actual": timezone.now(),
                "resultado_carga": carga.resultado,
                "tipo_carga": carga.tipo,
                "archivo_nombre": carga.archivo_nombre,
                "periodos_asistencia": periodos_asistencia,
            },
        )
    return render(
        request,
        "administracion/carga_datos.html",
        {
            "page_title": "Carga de datos",
            "fecha_actual": timezone.now(),
            "carga_error": carga.error or "La carga aún no ha terminado.",
        },
    )


@requiere_cargar_datos
@require_POST
def limpiar_datos_cargas_view(request):
    if request.POST.get("limpiar_cargas") != "LIMPIAR":
        messages.error(request, "La limpieza no fue confirmada.")
        return redirect("/administracion/?tab=carga_datos")
    resultado = limpiar_datos_cargas()
    messages.success(
        request,
        "Limpieza completada: "
        f"{resultado['matriculas']} matrículas, "
        f"{resultado['asistencias']} asistencias y "
        f"{resultado['alumnos']} alumnos eliminados.",
    )
    return redirect("/administracion/?tab=carga_datos")


@requiere_cargar_datos
@require_POST
def preparar_ambiente_prueba(request):
    if not settings.PERMITIR_AMBIENTE_PRUEBA:
        messages.error(
            request,
            "El ambiente de prueba está deshabilitado. "
            "Define PERMITIR_AMBIENTE_PRUEBA=1 en el entorno para usarlo.",
        )
        return redirect("administracion")
    try:
        creados = servicio_ambiente_prueba.preparar_ambiente_prueba()
    except servicio_ambiente_prueba.AmbientePruebaError as exc:
        messages.error(request, str(exc))
    else:
        if any(creados.values()):
            mensaje = (
                "Ambiente de prueba listo. Registros creados — "
                f"períodos: {creados['periodos']}, cursos: {creados['cursos']}, "
                f"profesores jefe: {creados['profesores_jefe']}, "
                f"cursos asignados a inspectores: {creados['funcionario_cursos']}, "
                f"roles: {creados['roles']}, permisos: {creados['permisos']}, "
                f"permisos de roles: {creados['permisos_rol']}, "
                f"estados que notifican a roles: {creados['estados_rol']}, "
                f"cargos: {creados['cargos']}, funcionarios: {creados['funcionarios']}, "
                f"cuentas: {creados['cuentas']}."
            )
            aviso = servicio_ambiente_prueba.aviso_sin_estados(creados)
            if aviso:
                mensaje = f"{mensaje} {aviso}"
            messages.success(request, mensaje)
        else:
            messages.success(request, "El ambiente de prueba ya estaba preparado; no se creó nada.")
    return redirect("administracion")


# ─────────────────────────── Personal (cuentas desde el Excel) ───────────────

TAB_PERSONAL = "/administracion/?tab=personal"


def _informe_personal(request, filas, resultado):
    """Pantalla del informe de la carga de personal. Solo ofrece confirmar si no hay problemas y hay algo nuevo."""
    puede_confirmar = not resultado.problemas and bool(resultado.cuentas_nuevas or resultado.funcionarios_nuevos)
    return render(request, "administracion/personal_informe.html", {
        "page_title": "Carga de personal",
        "resultado": resultado,
        "mapeo": [
            {"funcion": funcion, "cargo": cargo, "rol": rol, "personas": personas}
            for (funcion, cargo, rol), personas in sorted(
                resultado.mapeo.items(), key=lambda item: (item[0][2], item[0][0].lower()),
            )
        ],
        "cuentas_por_rol": sorted(resultado.cuentas_por_rol.items()),
        "puede_confirmar": puede_confirmar,
        "datos": personal_web.empaquetar(filas, request.user.pk) if puede_confirmar else "",
    })


@requiere_cargar_datos
@require_POST
def revisar_personal(request):
    """Lee la planilla subida y muestra el informe de lo que se crearía, sin guardar nada."""
    archivo = request.FILES.get("archivo")
    if archivo is None:
        messages.error(request, "Elige el archivo Excel (.xlsx) del personal.")
        return redirect(TAB_PERSONAL)
    try:
        filas = personal_web.leer_subida(archivo)
        resultado = servicio_accesos.crear_accesos(filas, aplicar=False)
    except AccesosError as exc:
        messages.error(request, str(exc))
        return redirect(TAB_PERSONAL)
    return _informe_personal(request, filas, resultado)


@requiere_cargar_datos
@require_POST
def confirmar_personal(request):
    """Crea los cargos, funcionarios y cuentas del informe. Todo o nada: con un solo problema no guarda nada."""
    try:
        filas = personal_web.desempaquetar(request.POST.get("datos", ""), request.user.pk)
        resultado = servicio_accesos.crear_accesos(filas, aplicar=True)
    except AccesosError as exc:
        messages.error(request, str(exc))
        return redirect(TAB_PERSONAL)
    except IntegrityError:
        messages.error(
            request, "El personal cambió mientras confirmabas. No se guardó nada: sube el archivo de nuevo.",
        )
        return redirect(TAB_PERSONAL)
    if not resultado.aplicado:
        # Algo cambió desde el informe (por ejemplo, alguien creó a una de esas personas con otros datos).
        return _informe_personal(request, filas, resultado)
    por_rol = ", ".join(f"{cantidad} {rol}" for rol, cantidad in sorted(resultado.cuentas_por_rol.items()))
    mensaje = (
        f"Personal cargado. Funcionarios nuevos: {resultado.funcionarios_nuevos}. "
        f"Cuentas nuevas: {resultado.cuentas_nuevas}" + (f" ({por_rol})" if por_rol else "") + ". "
        f"Ya tenían cuenta: {resultado.ya_existian}."
    )
    if resultado.roles_nuevos:
        mensaje += f" Roles creados: {', '.join(resultado.roles_nuevos)}."
    if resultado.avisos:
        mensaje += " " + " ".join(resultado.avisos)
    messages.success(request, mensaje)
    return redirect(TAB_PERSONAL)


# ─────────────────────────── Cargos y Periodos ───────────────────────────────

@requiere_cargar_datos
def crear_cargo(request):
    if request.method == "POST":
        form = CargoForm(request.POST)
        if form.is_valid():
            cargo = form.save()
            messages.success(request, f"Cargo '{cargo.nombre}' creado exitosamente.")
            next_url = request.GET.get("next") or request.POST.get("next")
            if next_url:
                return redirect(next_url)
            return redirect("administracion")
    else:
        form = CargoForm()

    return render(request, "administracion/cargo_form.html", {
        "page_title": "Nuevo Cargo",
        "form": form,
        "next": request.GET.get("next", ""),
    })


@requiere_cargar_datos
def crear_periodo(request):
    if request.method == "POST":
        form = PeriodoForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                periodo = form.save()
                cursos_creados = crear_cursos_base(periodo)
            messages.success(
                request,
                f"Período Académico {periodo.anio} creado exitosamente con {cursos_creados} cursos "
                "(I a IV medio, A a C), sin profesor jefe.",
            )
            next_url = request.GET.get("next") or request.POST.get("next")
            if next_url:
                return redirect(next_url)
            return redirect("administracion")
    else:
        form = PeriodoForm()

    return render(request, "administracion/periodo_form.html", {
        "page_title": "Nuevo Período Académico",
        "form": form,
        "next": request.GET.get("next", ""),
    })


@requiere_cargar_datos
def editar_periodo(request, periodo_id):
    periodo = get_object_or_404(PeriodoAcademico, pk=periodo_id)
    if request.method == "POST":
        form = PeriodoForm(request.POST, instance=periodo)
        if form.is_valid():
            form.save()
            messages.success(request, f"Período Académico {periodo.anio} actualizado exitosamente.")
            return redirect("administracion")
    else:
        form = PeriodoForm(instance=periodo)

    return render(request, "administracion/periodo_form.html", {
        "page_title": "Editar Período Académico",
        "form": form,
        "periodo": periodo,
    })


# ─────────────────────────── Matrículas ──────────────────────────────────────

@requiere_cargar_datos
@transaction.atomic
def matricular_alumno(request):
    if request.method == "POST":
        alumno_form = AlumnoForm(request.POST)
        matricula_form = MatriculaForm(request.POST)

        apoderado_forms = []
        relacion_forms = []
        for i in _indices_apoderados(request.POST):
            prefix = f"apoderado_{i}"
            existing_id = request.POST.get(f"{prefix}-existing_id")
            apoderado_instance = (
                Apoderado.objects.filter(pk=existing_id).first()
                if existing_id
                else None
            )
            apoderado_forms.append(
                ApoderadoForm(
                    request.POST,
                    prefix=prefix,
                    instance=apoderado_instance,
                )
            )
            relacion_forms.append(AlumnoApoderadoForm(request.POST, prefix=f"relacion_{i}"))

        all_valid = alumno_form.is_valid() and matricula_form.is_valid()
        apoderados_valid = all(f.is_valid() for f in apoderado_forms + relacion_forms)

        if all_valid and apoderados_valid:
            try:
                alumno = alumno_form.save()
                estado_vigente, _ = EstadoMatricula.objects.get_or_create(
                    nombre=ESTADO_MATRICULA_VIGENTE,
                    defaults={"descripcion": ESTADOS_MATRICULA[ESTADO_MATRICULA_VIGENTE]},
                )
                matricula = matricula_form.save(commit=False)
                matricula.alumno = alumno
                matricula.estado_matricula = estado_vigente
                matricula.save()

                for ap_form, rel_form in zip(apoderado_forms, relacion_forms):
                    apoderado = _guardar_apoderado(
                        ap_form,
                        request.POST.get(f"{ap_form.prefix}-existing_id"),
                    )
                    AlumnoApoderado.objects.create(
                        alumno=alumno,
                        apoderado=apoderado,
                        tipo_relacion=rel_form.cleaned_data["tipo_relacion"],
                        recibe_notificaciones=rel_form.cleaned_data["recibe_notificaciones"],
                    )

                messages.success(request, f"Alumno {alumno.nombre} matriculado exitosamente.")
                return redirect("administracion")

            except Exception as e:
                messages.error(request, f"Error al matricular: {e}")

        return render(request, "administracion/matricular.html", {
            "page_title": "Nueva Matrícula",
            "alumno_form": alumno_form,
            "matricula_form": matricula_form,
            "apoderado_forms": list(zip(apoderado_forms, relacion_forms)),
            "apoderado_count": len(apoderado_forms),
            "apoderados_disponibles": Apoderado.objects.order_by("nombre"),
        })

    # GET
    alumno_form = AlumnoForm()
    matricula_form = MatriculaForm()
    apoderado_forms = [ApoderadoForm(prefix="apoderado_0")]
    relacion_forms = [AlumnoApoderadoForm(prefix="relacion_0")]

    return render(request, "administracion/matricular.html", {
        "page_title": "Nueva Matrícula",
        "alumno_form": alumno_form,
        "matricula_form": matricula_form,
        "apoderado_forms": list(zip(apoderado_forms, relacion_forms)),
        "apoderado_count": 1,
        "apoderados_disponibles": Apoderado.objects.order_by("nombre"),
    })


@requiere_cargar_datos
@transaction.atomic
def editar_matricula(request, matricula_id):
    matricula = get_object_or_404(Matricula, pk=matricula_id, fecha_termino__isnull=True)
    alumno = matricula.alumno
    relaciones_existentes = AlumnoApoderado.objects.filter(alumno=alumno).select_related("apoderado")

    if request.method == "POST":
        alumno_form = AlumnoForm(request.POST, instance=alumno)
        matricula_form = MatriculaForm(request.POST, instance=matricula)

        apoderado_forms = []
        relacion_forms = []
        relaciones_existentes_lista = list(relaciones_existentes)
        for posicion, i in enumerate(_indices_apoderados(request.POST)):
            relacion_inst = (
                relaciones_existentes_lista[posicion]
                if posicion < len(relaciones_existentes_lista)
                else None
            )
            apoderado_inst = relacion_inst.apoderado if relacion_inst else None
            apoderado_forms.append(
                ApoderadoForm(request.POST, prefix=f"apoderado_{i}", instance=apoderado_inst)
            )
            relacion_forms.append(
                AlumnoApoderadoForm(request.POST, prefix=f"relacion_{i}", instance=relacion_inst)
            )

        all_valid = alumno_form.is_valid() and matricula_form.is_valid()
        apoderados_valid = all(f.is_valid() for f in apoderado_forms + relacion_forms)

        if all_valid and apoderados_valid:
            alumno_form.save()
            matricula_form.save()

            relaciones_existentes.delete()
            for ap_form, rel_form in zip(apoderado_forms, relacion_forms):
                apoderado = _guardar_apoderado(ap_form)

                AlumnoApoderado.objects.create(
                    alumno=alumno,
                    apoderado=apoderado,
                    tipo_relacion=rel_form.cleaned_data["tipo_relacion"],
                    recibe_notificaciones=rel_form.cleaned_data["recibe_notificaciones"],
                )

            messages.success(request, f"Matrícula de {alumno.nombre} actualizada exitosamente.")
            return redirect("administracion")

        return render(request, "administracion/editar_matricula.html", {
            "page_title": "Editar Matrícula",
            "alumno_form": alumno_form,
            "matricula_form": matricula_form,
            "apoderado_forms": list(zip(apoderado_forms, relacion_forms)),
            "apoderado_count": len(apoderado_forms),
            "matricula": matricula,
        })

    # GET
    alumno_form = AlumnoForm(instance=alumno)
    matricula_form = MatriculaForm(instance=matricula)
    apoderado_forms = []
    relacion_forms = []
    for i, rel in enumerate(relaciones_existentes):
        apoderado_forms.append(ApoderadoForm(prefix=f"apoderado_{i}", instance=rel.apoderado))
        relacion_forms.append(AlumnoApoderadoForm(prefix=f"relacion_{i}", instance=rel))

    if not apoderado_forms:
        apoderado_forms = [ApoderadoForm(prefix="apoderado_0")]
        relacion_forms = [AlumnoApoderadoForm(prefix="relacion_0")]

    return render(request, "administracion/editar_matricula.html", {
        "page_title": "Editar Matrícula",
        "alumno_form": alumno_form,
        "matricula_form": matricula_form,
        "apoderado_forms": list(zip(apoderado_forms, relacion_forms)),
        "apoderado_count": len(apoderado_forms),
        "matricula": matricula,
    })


@requiere_cargar_datos
@require_POST
@transaction.atomic
def eliminar_alumnos(request):
    form = EliminarAlumnosForm(request.POST)
    if not form.is_valid():
        for error in form.errors.get("alumnos", []):
            messages.error(request, error)
        return redirect("administracion")

    alumnos = list(form.cleaned_data["alumnos"].order_by("nombre", "pk"))
    if request.POST.get("confirmar") == "si":
        Alumno.objects.filter(pk__in=[alumno.pk for alumno in alumnos]).delete()
        messages.success(
            request,
            f"Se eliminaron permanentemente {len(alumnos)} alumno(s) y sus registros asociados.",
        )
        return redirect("administracion")

    return render(request, "administracion/eliminar_alumnos.html", {
        "page_title": "Confirmar eliminación de alumnos",
        "alumnos": alumnos,
    })


# ─────────────────────────── Cursos ──────────────────────────────────────────

@requiere_cargar_datos
def crear_curso(request):
    if request.method == "POST":
        form = CursoForm(request.POST)
        if form.is_valid():
            curso = form.save()
            messages.success(request, f"Curso {curso} creado exitosamente.")
            return redirect("administracion")
    else:
        form = CursoForm()

    return render(request, "administracion/curso_form.html", {
        "page_title": "Nuevo Curso",
        "form": form,
    })


@requiere_cargar_datos
def editar_curso(request, curso_id):
    curso = get_object_or_404(Curso, pk=curso_id)
    if request.method == "POST":
        form = CursoForm(request.POST, instance=curso)
        if form.is_valid():
            form.save()
            messages.success(request, f"Curso {curso} actualizado exitosamente.")
            return redirect("administracion")
    else:
        form = CursoForm(instance=curso)

    return render(request, "administracion/curso_form.html", {
        "page_title": "Editar Curso",
        "form": form,
        "curso": curso,
    })


@requiere_cargar_datos
@require_POST
def eliminar_curso(request, curso_id):
    curso = get_object_or_404(Curso.objects.select_related("periodo"), pk=curso_id)
    nombre = f"{curso.nivel_romano}° Medio {curso.grupo} ({curso.periodo.anio})"
    motivos = motivos_para_conservar_curso(curso)
    if motivos:
        messages.error(request, f"No se puede eliminar el curso {nombre}: {', '.join(motivos)}.")
    else:
        curso.delete()
        messages.success(request, f"Curso {nombre} eliminado.")
    return redirect("/administracion/?tab=cursos")


# ─────────────────────────── Funcionarios ────────────────────────────────────

@requiere_cargar_datos
def crear_funcionario(request):
    # Quien además puede gestionar accesos crea la cuenta de acceso en el mismo paso (casilla opcional).
    clase = FuncionarioConCuentaForm if puede_gestionar_accesos(funcionario_actual(request)) else FuncionarioForm
    if request.method == "POST":
        form = clase(request.POST)
        if form.is_valid():
            try:
                funcionario = form.save()
            except CuentaError as error:
                messages.error(request, str(error))
            else:
                mensaje = f"Funcionario {funcionario.nombre} creado exitosamente."
                cuenta = getattr(form, "cuenta", None)
                if cuenta is not None:
                    mensaje += f" Su cuenta quedó creada con el rol «{cuenta.rol.nombre}»: entrará con Google usando {funcionario.email}."
                messages.success(request, mensaje)
                return redirect("administracion")
    else:
        form = clase()

    return render(request, "administracion/funcionario_form.html", {
        "page_title": "Nuevo Funcionario",
        "form": form,
    })


@requiere_cargar_datos
def editar_funcionario(request, funcionario_id):
    funcionario = get_object_or_404(Funcionario, pk=funcionario_id)
    if request.method == "POST":
        form = FuncionarioEdicionForm(request.POST, instance=funcionario)
        if form.is_valid():
            form.save()
            messages.success(request, f"Funcionario {funcionario.nombre} actualizado exitosamente.")
            return redirect("administracion")
    else:
        form = FuncionarioEdicionForm(instance=funcionario)

    return render(request, "administracion/funcionario_form.html", {
        "page_title": "Editar Funcionario",
        "form": form,
        "funcionario": funcionario,
    })
