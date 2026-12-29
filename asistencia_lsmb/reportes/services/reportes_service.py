from datetime import date
from io import BytesIO

from django.core.files.base import ContentFile
from django.db.models import Q
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

from reportes.queries.reportes_query import (
    contar_alumnos_por_curso,
    obtener_cursos,
    obtener_resumen_por_mes,
    obtener_resumen_por_curso,
)
from asistencia.models import Asistencia_Alumnos, Paso_Lista
from academico.models import Matricula

MESES_NOMBRE = (
    "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
    "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
)


def limite_semestre(periodo, semestre):
    """Devuelve el rango solicitado, acotado al período académico."""
    if semestre == "3":
        return periodo.fecha_inicio, periodo.fecha_fin
    if semestre == "1":
        inicio, fin = date(periodo.anio, 1, 1), date(periodo.anio, 6, 30)
    else:
        inicio, fin = date(periodo.anio, 7, 1), date(periodo.anio, 12, 31)
    return max(periodo.fecha_inicio, inicio), min(periodo.fecha_fin, fin)


def nombre_rango(semestre):
    return {
        "1": "Semestre 1",
        "2": "Semestre 2",
        "3": "Año completo",
    }[semestre]


def sufijo_rango(semestre):
    return "anio_completo" if semestre == "3" else f"semestre_{semestre}"


def describir_alcance_cursos(cursos_incluidos, cursos_disponibles):
    incluidos = sorted(cursos_incluidos, key=lambda curso: (curso.nivel, curso.grupo))
    disponibles_ids = {curso.pk for curso in cursos_disponibles}
    incluidos_ids = {curso.pk for curso in incluidos}
    grupos = {}
    for curso in incluidos:
        grupos.setdefault(curso.nivel, (curso.nivel_romano, []))[1].append(
            curso.grupo
        )

    detalle = " · ".join(
        f"{nivel_romano}°: {', '.join(grupos[nivel][1])}"
        for nivel, (nivel_romano, _) in sorted(grupos.items())
    )
    cantidad = (
        f"Todos ({len(disponibles_ids)})"
        if disponibles_ids and incluidos_ids == disponibles_ids
        else f"{len(incluidos)} de {len(disponibles_ids)}"
    )
    return f"{cantidad} — {detalle}" if detalle else cantidad


def resolver_filtros(request, periodos, alcance):
    """Período, semestre y cursos pedidos. Solo entrega cursos del alcance de la sesión."""
    anios = {str(periodo.anio): periodo for periodo in periodos}
    anio_actual = str(timezone.localdate().year)
    parametros = request.POST if request.method == "POST" else request.GET
    anio = parametros.get("anio") or (
        anio_actual if anio_actual in anios else next(iter(anios), "")
    )
    periodo = anios.get(anio) or (periodos[0] if periodos else None)

    semestre = parametros.get("semestre", "3")
    if semestre not in {"1", "2", "3"}:
        semestre = "3"

    visibles = alcance.curso_ids(periodo)
    cursos = [curso for curso in obtener_cursos(periodo) if visibles is None or curso.pk in visibles]
    cursos_ids = {
        int(valor)
        for valor in parametros.getlist("curso")
        if valor.isdigit()
    }
    # Distingue "sin filtro" (todos) de una selección explícita sin cursos.
    hay_filtro_cursos = (
        parametros.get("cursos_filtrados") == "1"
        or bool(parametros.getlist("curso"))
    )
    cursos_en_periodo = [curso for curso in cursos if curso.pk in cursos_ids]
    if not hay_filtro_cursos or (cursos_ids and not cursos_en_periodo):
        cursos_seleccionados = cursos
    else:
        cursos_seleccionados = cursos_en_periodo
    return periodo, semestre, cursos, cursos_seleccionados


def preparar_vista_previa(periodo, semestre, cursos, cursos_seleccionados):
    if not periodo:
        return {
            "filas": [],
            "indicadores": [
                ("Asistencia general", "0.0%"),
                ("Ausencias", "0"),
                ("Cursos", "0"),
                ("Registros", "0"),
            ],
            "fecha_inicio": None,
            "fecha_fin": None,
        }

    fecha_inicio, fecha_fin = limite_semestre(periodo, semestre)
    cursos_filtrados = cursos_seleccionados
    resumen = obtener_resumen_por_curso(
        periodo,
        fecha_inicio,
        fecha_fin,
        cursos_filtrados,
    )

    filas = []
    total_registros = total_ausencias = 0
    for curso in cursos_filtrados:
        datos = resumen.get(curso.pk, {"total": 0, "ausencias": 0, "dias": 0})
        total = datos["total"]
        ausencias = datos["ausencias"]
        total_registros += total
        total_ausencias += ausencias
        asistencia = (total - ausencias) * 100 / total if total else None
        filas.append([
            f"{curso.nivel_romano}°{curso.grupo}",
            curso.profesor_jefe.nombre if curso.profesor_jefe else "Sin asignar",
            contar_alumnos_por_curso(curso, periodo, fecha_inicio, fecha_fin),
            datos["dias"],
            f"{asistencia:.1f}%" if asistencia is not None else "Sin datos",
            (
                "Óptimo"
                if asistencia is not None and asistencia >= 90
                else "Atención" if asistencia is not None else "Sin datos"
            ),
        ])

    porcentaje = (
        (total_registros - total_ausencias) * 100 / total_registros
        if total_registros
        else 0
    )
    return {
        "filas": filas,
        "indicadores": [
            ("Asistencia general", f"{porcentaje:.1f}%"),
            ("Ausencias", str(total_ausencias)),
            ("Cursos", str(len(filas))),
            ("Registros", str(total_registros)),
        ],
        "fecha_inicio": fecha_inicio,
        "fecha_fin": fecha_fin,
    }


def obtener_datos_planilla_curso(curso, fecha_inicio, fecha_fin):
    # Incluye matrículas que estuvieron vigentes en algún momento del rango solicitado.
    matriculas = list(
        Matricula.objects.filter(
            curso=curso,
            periodo=curso.periodo,
            fecha_matricula__lte=fecha_fin,
        )
        .filter(
            Q(fecha_termino__isnull=True)
            | Q(fecha_termino__gte=fecha_inicio)
        )
        .select_related("alumno")
        .order_by("alumno__nombre")
    )

    matriculas_por_alumno = {
        matricula.alumno_id: matricula
        for matricula in matriculas
    }
    asistencias = (
        Asistencia_Alumnos.objects.filter(
            paso_lista__curso=curso,
            paso_lista__fecha__gte=fecha_inicio,
            paso_lista__fecha__lte=fecha_fin,
        )
        .filter(alumno_id__in=matriculas_por_alumno.keys())
        .values_list(
            "alumno_id",
            "paso_lista__fecha",
            "tipo_asistencia__cuenta_como_ausencia",
            "justificacion__estado_solicitud__cubre_ausencia",
        )
    )

    meses = {}
    fechas_trabajadas = set(
        Paso_Lista.objects.filter(
            curso=curso,
            fecha__gte=fecha_inicio,
            fecha__lte=fecha_fin,
        ).values_list("fecha", flat=True)
    )
    mes_actual = fecha_inicio.month
    anio_actual = fecha_inicio.year
    while date(anio_actual, mes_actual, 1) <= date(fecha_fin.year, fecha_fin.month, 1):
        meses[mes_actual] = set(
            paso_fecha
            for paso_fecha in fechas_trabajadas
            if paso_fecha.year == anio_actual and paso_fecha.month == mes_actual
        )
        if mes_actual == 12:
            mes_actual = 1
            anio_actual += 1
        else:
            mes_actual += 1

    conteos = {
        matricula.alumno_id: {
            mes: {"asistidos": set(), "licencias": set()}
            for mes in meses
        }
        for matricula in matriculas
    }
    # Los conjuntos por fecha evitan contar dos veces al alumno en un mismo día.
    for (
        alumno_id,
        clave_fecha,
        cuenta_como_ausencia,
        cubre_ausencia,
    ) in asistencias:
        mes = clave_fecha.month
        matricula = matriculas_por_alumno.get(alumno_id)
        if clave_fecha < matricula.fecha_matricula or (
            matricula.fecha_termino and clave_fecha > matricula.fecha_termino
        ):
            continue
        if cuenta_como_ausencia:
            if cubre_ausencia:
                conteos[alumno_id][mes]["licencias"].add(clave_fecha)
        else:
            conteos[alumno_id][mes]["asistidos"].add(clave_fecha)

    dias_trabajados = {}
    for mes, fechas in meses.items():
        dias_trabajados[mes] = len(fechas)

    filas = []
    for numero, matricula in enumerate(matriculas, start=1):
        alumno = matricula.alumno
        retirado = bool(
            matricula.fecha_termino
            and matricula.fecha_termino <= fecha_fin
        )
        mensual = conteos[alumno.pk]
        asistidos = sum(
            len(datos["asistidos"])
            for datos in mensual.values()
        )
        licencias = sum(
            len(datos["licencias"])
            for datos in mensual.values()
        )
        dias_total = sum(
            1
            for fecha in fechas_trabajadas
            if matricula.fecha_matricula <= fecha
            and (
                matricula.fecha_termino is None
                or fecha <= matricula.fecha_termino
            )
        )
        # Si se retiró durante el rango, se informa el retiro en vez de un porcentaje parcial.
        porcentaje = (
            None
            if retirado or dias_total == 0
            else (asistidos + licencias) / dias_total
        )
        filas.append({
            "numero": numero,
            "fecha_matricula": matricula.fecha_matricula,
            "fecha_retiro": matricula.fecha_termino,
            "nombre": alumno.nombre,
            "mensual": mensual,
            "asistidos": "Retirado" if retirado else asistidos,
            "licencias": licencias,
            "porcentaje": "Retirado" if retirado else porcentaje,
        })
    return meses, dias_trabajados, filas


def _columnas_meses(fecha_inicio, fecha_fin):
    meses = []
    cursor = date(fecha_inicio.year, fecha_inicio.month, 1)
    while cursor <= date(fecha_fin.year, fecha_fin.month, 1):
        meses.append(cursor.month)
        if cursor.month == 12:
            cursor = date(cursor.year + 1, 1, 1)
        else:
            cursor = date(cursor.year, cursor.month + 1, 1)
    return meses


def _valores_fila_planilla(fila, meses):
    valores = [
        fila["numero"],
        fila["fecha_matricula"],
        fila["fecha_retiro"],
        fila["nombre"],
    ]
    for mes in meses:
        datos = fila["mensual"][mes]
        valores.extend((len(datos["asistidos"]), len(datos["licencias"])))
    valores.extend((fila["asistidos"], fila["licencias"], fila["porcentaje"]))
    return valores


def preparar_tabla_vista_previa(tipo, periodo, cursos, resumen):
    if not periodo:
        if tipo == "planilla":
            return ["Curso", "N°", "Fecha Matrícula", "Fecha Retiro", "Nombre Alumno"], []
        if tipo == "mensual":
            return [
                "Mes", "Curso", "Profesor jefe", "Alumnos",
                "Días trabajados", "Registros", "Ausencias", "% asistencia",
            ], []
        return [
            "Curso", "Profesor jefe", "Alumnos", "Días trab.", "% asist.", "Estado",
        ], []

    if tipo == "planilla":
        fecha_inicio, fecha_fin = resumen["fecha_inicio"], resumen["fecha_fin"]
        meses = _columnas_meses(fecha_inicio, fecha_fin)
        encabezados = [
            "Curso",
            "N°",
            "Fecha Matrícula",
            "Fecha Retiro",
            "Nombre Alumno",
        ]
        for mes in meses:
            encabezados.extend((
                f"{MESES_NOMBRE[mes - 1]} - Días Asistidos",
                f"{MESES_NOMBRE[mes - 1]} - Días Licencia",
            ))
        encabezados.extend(("Total Asistencia", "Total Licencias", "% Asistencia"))
        filas = []
        for curso in cursos:
            _, _, filas_curso = obtener_datos_planilla_curso(
                curso,
                fecha_inicio,
                fecha_fin,
            )
            nombre_curso = f"{curso.nivel_romano}°{curso.grupo}"
            for fila in filas_curso:
                valores = _valores_fila_planilla(fila, meses)
                valores[1] = valores[1].strftime("%d/%m/%Y")
                valores[2] = (
                    valores[2].strftime("%d/%m/%Y")
                    if valores[2]
                    else ""
                )
                if isinstance(valores[-1], float):
                    valores[-1] = f"{valores[-1] * 100:.1f}%"
                elif valores[-1] is None:
                    valores[-1] = ""
                filas.append([nombre_curso, *valores])
        return encabezados, filas

    if tipo == "mensual":
        encabezados, filas = preparar_filas_reporte_mensual(
            periodo,
            resumen["fecha_inicio"],
            resumen["fecha_fin"],
            cursos,
        )
        return encabezados, [
            [
                f"{valor * 100:.1f}%"
                if index == len(fila) - 1 and isinstance(valor, float)
                else ""
                if index == len(fila) - 1 and valor is None
                else valor
                for index, valor in enumerate(fila)
            ]
            for fila in filas
        ]

    return (
        ["Curso", "Profesor jefe", "Alumnos", "Días trab.", "% asist.", "Estado"],
        resumen["filas"],
    )


def preparar_filas_reporte_mensual(periodo, fecha_inicio, fecha_fin, cursos):
    encabezados = [
        "Mes",
        "Curso",
        "Profesor jefe",
        "Alumnos",
        "Días trabajados",
        "Registros",
        "Ausencias",
        "% asistencia",
    ]
    resumen = obtener_resumen_por_mes(
        periodo,
        fecha_inicio,
        fecha_fin,
        cursos,
    )
    # Cada fila combina el resumen mensual del curso con sus matrículas del mes.
    filas = []
    cursor = date(fecha_inicio.year, fecha_inicio.month, 1)
    while cursor <= date(fecha_fin.year, fecha_fin.month, 1):
        mes_inicio = max(fecha_inicio, cursor)
        if cursor.month == 12:
            siguiente_mes = date(cursor.year + 1, 1, 1)
        else:
            siguiente_mes = date(cursor.year, cursor.month + 1, 1)
        mes_fin = min(fecha_fin, date.fromordinal(siguiente_mes.toordinal() - 1))

        for curso in cursos:
            datos = resumen.get(
                (curso.pk, cursor.month),
                {"total": 0, "ausencias": 0, "dias": 0},
            )
            total = datos["total"]
            porcentaje = (
                (total - datos["ausencias"]) / total
                if total
                else None
            )
            filas.append([
                MESES_NOMBRE[cursor.month - 1],
                f"{curso.nivel_romano}°{curso.grupo}",
                curso.profesor_jefe.nombre if curso.profesor_jefe else "Sin asignar",
                contar_alumnos_por_curso(
                    curso,
                    periodo,
                    mes_inicio,
                    mes_fin,
                ),
                datos["dias"],
                total,
                datos["ausencias"],
                porcentaje,
            ])
        cursor = siguiente_mes
    return encabezados, filas


def generar_planilla_excel(
    periodo,
    semestre,
    vista_previa,
    cursos,
    resumen_cursos,
):
    workbook = Workbook()
    workbook.remove(workbook.active)

    fecha_inicio = vista_previa["fecha_inicio"]
    fecha_fin = vista_previa["fecha_fin"]

    alcance = workbook.create_sheet(title="Alcance")
    alcance.sheet_view.showGridLines = False
    alcance.page_setup.fitToWidth = 1
    alcance.sheet_properties.pageSetUpPr.fitToPage = True
    alcance.merge_cells("A1:F1")
    alcance["A1"] = "Alcance de la planilla de asistencia"
    alcance["A1"].font = Font(bold=True, size=14, color="FFFFFF")
    alcance["A1"].fill = PatternFill("solid", fgColor="1E3A8A")
    alcance["A1"].alignment = Alignment(horizontal="center")
    alcance["A3"] = "Período académico"
    alcance["B3"] = periodo.anio
    alcance["A4"] = "Rango"
    alcance["B4"] = (
        f"{nombre_rango(semestre)}: "
        f"{fecha_inicio:%d/%m/%Y} al {fecha_fin:%d/%m/%Y}"
    )
    alcance["A5"] = "Cursos incluidos"
    alcance.merge_cells("B5:F5")
    alcance["B5"] = resumen_cursos
    for fila in range(3, 6):
        etiqueta = alcance.cell(row=fila, column=1)
        etiqueta.font = Font(bold=True, color="1E3A8A")
        etiqueta.fill = PatternFill("solid", fgColor="EAF0F8")
        alcance.cell(row=fila, column=2).alignment = Alignment(
            vertical="center",
            wrap_text=True,
        )
    alcance.row_dimensions[5].height = 32
    alcance.column_dimensions["A"].width = 22
    for columna in "BCDEF":
        alcance.column_dimensions[columna].width = 18

    for curso in cursos:
        nombre_hoja = f"{curso.nivel_romano}{curso.grupo}"
        hoja = workbook.create_sheet(title=nombre_hoja[:31])
        hoja.sheet_view.showGridLines = False
        hoja.freeze_panes = "F4"
        hoja.page_setup.orientation = "landscape"
        hoja.page_setup.fitToWidth = 1
        hoja.sheet_properties.pageSetUpPr.fitToPage = True
        hoja.page_margins = PageMargins(
            left=0.25,
            right=0.25,
            top=0.5,
            bottom=0.5,
        )

        meses, dias_trabajados, filas = obtener_datos_planilla_curso(
            curso,
            fecha_inicio,
            fecha_fin,
        )
        lista_meses = list(meses)

        hoja.merge_cells(start_row=1, start_column=1, end_row=1, end_column=4)
        hoja["A1"] = f"Cálculo Asistencia {curso.nivel_romano}° {curso.grupo}"
        hoja["A1"].font = Font(bold=True, size=14, color="FFFFFF")
        hoja["A1"].fill = PatternFill("solid", fgColor="1E3A8A")
        hoja["A1"].alignment = Alignment(horizontal="center")

        hoja.append([])
        hoja.append([])

        hoja["A2"] = "N°"
        hoja["B2"] = "Fecha Matrícula"
        hoja["C2"] = "Fecha Retiro"
        hoja["D2"] = "Nombre Alumno"
        encabezado_final = 4 + len(lista_meses) * 2 + 3
        for mes in lista_meses:
            col = 5 + (lista_meses.index(mes) * 2)
            hoja.cell(row=2, column=col, value=MESES_NOMBRE[mes - 1])
            hoja.cell(row=2, column=col + 1, value="")
            hoja.merge_cells(
                start_row=2,
                start_column=col,
                end_row=2,
                end_column=col + 1,
            )

        hoja.cell(row=2, column=encabezado_final - 2, value="Total Asistencia")
        hoja.cell(row=2, column=encabezado_final - 1, value="Total Licencias")
        hoja.cell(row=2, column=encabezado_final, value="% Asistencia")

        hoja["A3"] = "N°"
        hoja["B3"] = "Fecha Matrícula"
        hoja["C3"] = "Fecha Retiro"
        hoja["D3"] = "Nombre Alumno"
        for mes in lista_meses:
            col = 5 + (lista_meses.index(mes) * 2)
            hoja.cell(row=3, column=col, value="Días Asistidos")
            hoja.cell(row=3, column=col + 1, value="Días Licencia")
        hoja.cell(row=3, column=encabezado_final - 2, value="Total")
        hoja.cell(row=3, column=encabezado_final - 1, value="Total")
        hoja.cell(row=3, column=encabezado_final, value="%")

        for mes in lista_meses:
            col = 5 + (lista_meses.index(mes) * 2)
            hoja.cell(row=1, column=col, value=f"Días Trabajados: {dias_trabajados[mes]}")
            hoja.merge_cells(
                start_row=1,
                start_column=col,
                end_row=1,
                end_column=col + 1,
            )

        for columna in range(1, encabezado_final + 1):
            for fila in (2, 3):
                celda = hoja.cell(row=fila, column=columna)
                celda.font = Font(bold=True, color="FFFFFF")
                celda.fill = PatternFill("solid", fgColor="1E3A8A")
                celda.alignment = Alignment(
                    horizontal="center",
                    vertical="center",
                    wrap_text=True,
                )

        for fila_numero, fila in enumerate(filas, start=4):
            valores = _valores_fila_planilla(fila, lista_meses)
            for columna, valor in enumerate(valores, start=1):
                hoja.cell(row=fila_numero, column=columna, value=valor)
            if isinstance(valores[-1], float):
                hoja.cell(row=fila_numero, column=encabezado_final).number_format = "0.0%"

            for columna in range(1, encabezado_final + 1):
                celda = hoja.cell(row=fila_numero, column=columna)
                celda.alignment = Alignment(vertical="center")

        anchos = {
            1: 6,
            2: 14,
            3: 14,
            4: 38,
        }
        for columna, ancho in anchos.items():
            hoja.column_dimensions[get_column_letter(columna)].width = ancho
        for columna in range(5, encabezado_final + 1):
            hoja.column_dimensions[get_column_letter(columna)].width = (
                17 if columna >= encabezado_final - 2 else 12
            )
        hoja.auto_filter.ref = f"A3:{get_column_letter(encabezado_final)}{3 + len(filas)}"

    archivo = BytesIO()
    workbook.save(archivo)
    archivo.seek(0)
    return ContentFile(
        archivo.getvalue(),
        name=f"planilla_asistencia_{periodo.anio}_{sufijo_rango(semestre)}.xlsx",
    )


def generar_reporte_resumen_excel(
    tipo,
    periodo,
    semestre,
    vista_previa,
    cursos,
    resumen_cursos,
):
    fecha_inicio = vista_previa["fecha_inicio"]
    fecha_fin = vista_previa["fecha_fin"]

    if tipo == "mensual":
        encabezados, filas = preparar_filas_reporte_mensual(
            periodo,
            fecha_inicio,
            fecha_fin,
            cursos,
        )
    elif tipo == "semestral":
        encabezados = [
            "Curso",
            "Profesor jefe",
            "Alumnos",
            "Días trab.",
            "% asist.",
            "Estado",
        ]
        filas = []
        for curso, profesor, alumnos, dias, porcentaje, estado in vista_previa["filas"]:
            valor_porcentaje = (
                float(porcentaje[:-1]) / 100
                if porcentaje.endswith("%")
                else porcentaje
            )
            filas.append([
                curso,
                profesor,
                alumnos,
                dias,
                valor_porcentaje,
                estado,
            ])
    else:
        raise ValueError(f"Tipo de reporte de resumen no admitido: {tipo}")

    workbook = Workbook()
    hoja = workbook.active
    if tipo == "mensual":
        hoja.title = "Resumen mensual"
    else:
        hoja.title = "Resumen anual" if semestre == "3" else "Resumen semestral"
    hoja.sheet_view.showGridLines = False
    hoja.freeze_panes = "A4"
    hoja.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(encabezados))
    hoja.cell(row=1, column=1, value=hoja.title)
    hoja.cell(row=1, column=1).font = Font(bold=True, size=14, color="FFFFFF")
    hoja.cell(row=1, column=1).fill = PatternFill("solid", fgColor="1E3A8A")
    hoja.cell(row=1, column=1).alignment = Alignment(horizontal="center")
    hoja.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(encabezados))
    hoja.cell(
        row=2,
        column=1,
        value=(
            f"Período {periodo.anio}, {nombre_rango(semestre)}: "
            f"{fecha_inicio:%d/%m/%Y} al {fecha_fin:%d/%m/%Y}"
        ),
    )
    hoja.cell(row=2, column=1).alignment = Alignment(horizontal="center")
    hoja.merge_cells(start_row=3, start_column=1, end_row=3, end_column=len(encabezados))
    hoja.cell(row=3, column=1, value=f"Cursos incluidos: {resumen_cursos}")
    hoja.cell(row=3, column=1).alignment = Alignment(
        horizontal="left",
        vertical="center",
        wrap_text=True,
    )
    hoja.row_dimensions[3].height = 30

    for columna, encabezado in enumerate(encabezados, start=1):
        celda = hoja.cell(row=4, column=columna, value=encabezado)
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="1E3A8A")
        celda.alignment = Alignment(horizontal="center", vertical="center")

    hoja.freeze_panes = "A5"
    columna_porcentaje = (
        len(encabezados) if tipo == "mensual" else len(encabezados) - 1
    )
    for numero_fila, fila in enumerate(filas, start=5):
        for columna, valor in enumerate(fila, start=1):
            celda = hoja.cell(row=numero_fila, column=columna, value=valor)
            celda.alignment = Alignment(vertical="center")
            if columna == columna_porcentaje:
                if isinstance(valor, float):
                    celda.number_format = "0.0%"

    hoja.auto_filter.ref = (
        f"A4:{get_column_letter(len(encabezados))}{4 + len(filas)}"
    )
    for columna in range(1, len(encabezados) + 1):
        hoja.column_dimensions[get_column_letter(columna)].width = 18
    if tipo == "mensual":
        hoja.column_dimensions["A"].width = 16
        hoja.column_dimensions["C"].width = 30
    else:
        hoja.column_dimensions["A"].width = 16
        hoja.column_dimensions["B"].width = 30

    archivo = BytesIO()
    workbook.save(archivo)
    archivo.seek(0)
    return ContentFile(
        archivo.getvalue(),
        name=f"reporte_{tipo}_{periodo.anio}_{sufijo_rango(semestre)}.xlsx",
    )
