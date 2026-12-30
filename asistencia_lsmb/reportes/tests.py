import datetime
import shutil
import tempfile
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from django.test import TestCase
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile

from academico.models import Alumno, Curso, EstadoMatricula, Matricula, PeriodoAcademico
from alertas.models import Cargo, Funcionario
from asistencia.models import (
    Asistencia_Alumnos,
    Estados_Solicitud,
    Justificaciones,
    Paso_Lista,
    Tipos_Asistencia,
)
from inicio.test_utils import crear_funcionario_autenticado
from reportes.models import ReporteGenerado
from reportes.services.retencion import expirar_archivos_reportes


class VistaPreviaReportesTests(TestCase):
    def setUp(self):
        self.sesion = crear_funcionario_autenticado(self.client)
        self.periodo = PeriodoAcademico.objects.create(
            anio=2026,
            fecha_inicio=datetime.date(2026, 3, 1),
            fecha_fin=datetime.date(2026, 12, 31),
        )
        self.curso_a = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="A")
        self.curso_b = Curso.objects.create(periodo=self.periodo, nivel=1, grupo="B")
        estado = EstadoMatricula.objects.get_or_create(nombre="vigente")[0]
        alumno = Alumno.objects.create(nombre="Estudiante", rut="11111111-1")
        Matricula.objects.create(
            alumno=alumno,
            curso=self.curso_a,
            periodo=self.periodo,
            estado_matricula=estado,
            fecha_matricula=self.periodo.fecha_inicio,
        )
        funcionario = Funcionario.objects.create(
            cargo=Cargo.objects.create(nombre="Inspector"),
            rut="22222222-2",
            nombre="Inspector",
            email="inspector-reportes@example.com",
        )
        tipo = Tipos_Asistencia.objects.create(nombre="Presente", cuenta_como_ausencia=False)
        paso = Paso_Lista.objects.create(
            curso=self.curso_a,
            funcionario=funcionario,
            fecha=datetime.date(2026, 4, 1),
        )
        Asistencia_Alumnos.objects.create(
            alumno=alumno,
            paso_lista=paso,
            tipo_asistencia=tipo,
        )

    def test_solo_muestra_tipos_de_reporte_disponibles(self):
        respuesta = self.client.get(
            reverse("reportes"),
            {"reporte": "alumno"},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["reporte_seleccionado"], "planilla")
        self.assertEqual(
            [tipo[0] for tipo in respuesta.context["tipos_reporte"]],
            ["planilla", "mensual", "semestral"],
        )

    def test_todos_los_cursos_se_seleccionan_por_defecto(self):
        respuesta = self.client.get(reverse("reportes"))

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(
            set(respuesta.context["cursos_seleccionados"]),
            {self.curso_a, self.curso_b},
        )

    def test_rango_predeterminado_es_anio_completo_y_mensual_detalla_todos_los_meses(self):
        respuesta = self.client.get(
            reverse("reportes"),
            {"reporte": "mensual"},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["semestre_seleccionado"], "3")
        self.assertEqual(respuesta.context["fecha_inicio"], datetime.date(2026, 3, 1))
        self.assertEqual(respuesta.context["fecha_fin"], datetime.date(2026, 12, 31))
        self.assertEqual(len(respuesta.context["filas"]), 20)
        self.assertEqual(respuesta.context["filas"][0][0], "Marzo")
        self.assertEqual(respuesta.context["filas"][-1][0], "Diciembre")

    def test_historial_se_pagina_y_conserva_los_filtros(self):
        ReporteGenerado.objects.bulk_create([
            ReporteGenerado(
                nombre=f"Reporte de prueba {numero}",
                tipo="planilla",
                periodo=self.periodo,
                semestre="3",
                generado_por=self.sesion,
            )
            for numero in range(12)
        ])

        respuesta = self.client.get(
            reverse("reportes"),
            {
                "page": "2",
                "reporte": "mensual",
                "anio": "2026",
                "semestre": "3",
                "curso": str(self.curso_a.pk),
            },
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["reportes_generados"].number, 2)
        self.assertEqual(len(respuesta.context["reportes_generados"]), 2)
        self.assertIn("page=1", respuesta.context["pagina_anterior_url"])
        self.assertIn("reporte=mensual", respuesta.context["pagina_anterior_url"])
        self.assertIn("curso=", respuesta.context["pagina_anterior_url"])
        self.assertIsNone(respuesta.context["pagina_siguiente_url"])

    def test_expira_archivo_tras_un_anio_y_conserva_el_registro(self):
        media_root = tempfile.mkdtemp()
        try:
            with self.settings(MEDIA_ROOT=media_root):
                antiguo = ReporteGenerado.objects.create(
                    nombre="Reporte antiguo",
                    tipo="planilla",
                    periodo=self.periodo,
                    semestre="3",
                    generado_por=self.sesion,
                    estado="completado",
                    creado_en=(
                        datetime.datetime.now(datetime.timezone.utc)
                        - datetime.timedelta(days=366)
                    ),
                    archivo=SimpleUploadedFile("antiguo.xlsx", b"contenido"),
                )
                archivo_antiguo = antiguo.archivo.path
                reciente = ReporteGenerado.objects.create(
                    nombre="Reporte reciente",
                    tipo="planilla",
                    periodo=self.periodo,
                    semestre="3",
                    generado_por=self.sesion,
                    estado="completado",
                    archivo=SimpleUploadedFile("reciente.xlsx", b"contenido"),
                )

                self.assertEqual(expirar_archivos_reportes(), 1)

                antiguo.refresh_from_db()
                reciente.refresh_from_db()
                self.assertEqual(antiguo.estado, "expirado")
                self.assertFalse(antiguo.archivo)
                self.assertFalse(Path(archivo_antiguo).exists())
                self.assertEqual(reciente.estado, "completado")
                self.assertTrue(reciente.archivo)

                respuesta = self.client.get(reverse("reportes"))
                self.assertContains(respuesta, "Archivo expirado")
        finally:
            shutil.rmtree(media_root, ignore_errors=True)

    def test_deseleccionar_todos_deja_vista_vacia_y_no_genera_reporte(self):
        respuesta = self.client.get(
            reverse("reportes"),
            {"cursos_filtrados": "1"},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["cursos_seleccionados"], [])
        self.assertEqual(respuesta.context["filas"], [])
        self.assertFalse(respuesta.context["hay_datos"])

        respuesta_generacion = self.client.post(
            reverse("generar_reporte"),
            {
                "reporte": "mensual",
                "formato": "Excel",
                "anio": "2026",
                "semestre": "1",
                "cursos_filtrados": "1",
            },
        )
        self.assertEqual(respuesta_generacion.status_code, 400)

    def test_aplica_periodo_semestre_y_curso_en_la_vista_previa(self):
        respuesta = self.client.get(
            reverse("reportes"),
            {"anio": "2026", "semestre": "1", "curso": str(self.curso_a.pk)},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["indicadores"][3][1], "1")
        self.assertEqual(respuesta.context["filas"][0][0], "I°A")
        self.assertEqual(len(respuesta.context["filas"]), 1)

    def test_semestre_sin_registros_muestra_cursos_sin_datos(self):
        respuesta = self.client.get(
            reverse("reportes"),
            {"anio": "2026", "semestre": "2", "curso": str(self.curso_a.pk)},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["indicadores"][3][1], "0")
        self.assertEqual(respuesta.context["filas"][0][-1], "")
        self.assertIn("% Asistencia", respuesta.context["encabezados"])

    def test_anio_completo_considera_ambos_semestres(self):
        alumno = Matricula.objects.get(curso=self.curso_a).alumno
        funcionario = Paso_Lista.objects.get(curso=self.curso_a).funcionario
        tipo = Tipos_Asistencia.objects.get(nombre="Presente")
        paso = Paso_Lista.objects.create(
            curso=self.curso_a,
            funcionario=funcionario,
            fecha=datetime.date(2026, 10, 1),
        )
        Asistencia_Alumnos.objects.create(
            alumno=alumno,
            paso_lista=paso,
            tipo_asistencia=tipo,
        )

        respuesta = self.client.get(
            reverse("reportes"),
            {
                "anio": "2026",
                "semestre": "3",
                "curso": str(self.curso_a.pk),
                "reporte": "semestral",
            },
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["fecha_inicio"], datetime.date(2026, 3, 1))
        self.assertEqual(respuesta.context["fecha_fin"], datetime.date(2026, 12, 31))
        self.assertEqual(respuesta.context["indicadores"][3][1], "2")
        self.assertEqual(respuesta.context["filas"][0][3], 2)

        media_root = tempfile.mkdtemp()
        try:
            with self.settings(MEDIA_ROOT=media_root):
                respuesta = self.client.post(
                    reverse("generar_reporte"),
                    {
                        "reporte": "semestral",
                        "formato": "Excel",
                        "anio": "2026",
                        "semestre": "3",
                        "curso": str(self.curso_a.pk),
                    },
                )

                self.assertEqual(respuesta.status_code, 200)
                contenido = b"".join(respuesta.streaming_content)
                libro = load_workbook(BytesIO(contenido), read_only=True)
                hoja = libro["Resumen anual"]
                self.assertIn("Año completo", hoja["A2"].value)
                self.assertIn("1 de 2 — I°: A", hoja["A3"].value)
                self.assertEqual(hoja["A4"].value, "Curso")
                self.assertEqual(hoja["D5"].value, 2)
                self.assertEqual(hoja["E5"].value, 1)

                reporte = ReporteGenerado.objects.get()
                self.assertEqual(reporte.semestre, "3")
                self.assertIn("Año completo", reporte.nombre)
                self.assertTrue(reporte.archivo.name.endswith("_anio_completo.xlsx"))
        finally:
            shutil.rmtree(media_root, ignore_errors=True)

    def test_ausencia_justificada_no_se_cuenta_como_ausencia(self):
        alumno = Matricula.objects.get(curso=self.curso_a).alumno
        funcionario = Paso_Lista.objects.get(curso=self.curso_a).funcionario
        tipo_ausente = Tipos_Asistencia.objects.create(
            nombre="Ausente",
            cuenta_como_ausencia=True,
        )
        estado_cubre = Estados_Solicitud.objects.create(
            nombre="Aprobada",
            cubre_ausencia=True,
        )
        justificacion = Justificaciones.objects.create(
            alumno=alumno,
            funcionario_resuelve=funcionario,
            estado_solicitud=estado_cubre,
            fecha_inicio=datetime.date(2026, 4, 2),
            fecha_fin=datetime.date(2026, 4, 2),
            resumen="Justificación de prueba",
        )
        paso = Paso_Lista.objects.create(
            curso=self.curso_a,
            funcionario=funcionario,
            fecha=datetime.date(2026, 4, 2),
        )
        Asistencia_Alumnos.objects.create(
            alumno=alumno,
            paso_lista=paso,
            tipo_asistencia=tipo_ausente,
            justificacion=justificacion,
        )

        respuesta = self.client.get(
            reverse("reportes"),
            {"anio": "2026", "semestre": "1", "curso": str(self.curso_a.pk)},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["indicadores"][1][1], "0")
        self.assertEqual(respuesta.context["indicadores"][0][1], "100.0%")

    def test_generar_planilla_excel_crea_archivo_e_historial(self):
        vista_previa = self.client.get(
            reverse("reportes"),
            {
                "reporte": "planilla",
                "anio": "2026",
                "semestre": "1",
                "curso": str(self.curso_a.pk),
            },
        )
        self.assertEqual(
            vista_previa.context["encabezados"][:5],
            [
                "Curso",
                "N°",
                "Fecha Matrícula",
                "Fecha Retiro",
                "Nombre Alumno",
            ],
        )
        self.assertEqual(vista_previa.context["filas"][0][0], "I°A")
        self.assertEqual(vista_previa.context["filas"][0][4], "Estudiante")
        self.assertEqual(vista_previa.context["filas"][0][7:9], [1, 0])
        self.assertEqual(vista_previa.context["filas"][0][-3:], [1, 0, "100.0%"])

        media_root = tempfile.mkdtemp()
        try:
            with self.settings(MEDIA_ROOT=media_root):
                respuesta = self.client.post(
                    reverse("generar_reporte"),
                    {
                        "reporte": "planilla",
                        "formato": "Excel",
                        "anio": "2026",
                        "semestre": "1",
                        "curso": str(self.curso_a.pk),
                    },
                )

                self.assertEqual(respuesta.status_code, 200)
                self.assertIn(
                    "application/vnd.openxmlformats-officedocument",
                    respuesta["Content-Type"],
                )
                contenido = b"".join(respuesta.streaming_content)
                libro = load_workbook(BytesIO(contenido), read_only=True)
                self.assertEqual(libro.sheetnames[0], "Alcance")
                alcance = libro["Alcance"]
                self.assertEqual(alcance["A3"].value, "Período académico")
                self.assertEqual(alcance["B4"].value, "Semestre 1: 01/03/2026 al 30/06/2026")
                self.assertEqual(alcance["B5"].value, "1 de 2 — I°: A")
                hoja = libro["IA"]
                self.assertEqual(
                    hoja["A1"].value,
                    "Cálculo Asistencia I° A",
                )
                self.assertEqual(hoja["D4"].value, "Estudiante")

                reporte = ReporteGenerado.objects.get()
                self.assertEqual(reporte.tipo, "planilla")
                self.assertEqual(reporte.estado, "completado")
                self.assertEqual(reporte.cursos_ids, [self.curso_a.pk])
                self.assertEqual(reporte.filtros["cursos_total"], 2)
                self.assertFalse(reporte.filtros["todos_los_cursos"])
                self.assertTrue(reporte.archivo.name.endswith(".xlsx"))
                self.assertEqual(reporte.generado_por, self.sesion)
                self.assertContains(
                    self.client.get(reverse("reportes")),
                    "1 de 2",
                )
        finally:
            shutil.rmtree(media_root, ignore_errors=True)

    def test_planilla_cuenta_ausencia_justificada_como_licencia(self):
        funcionario = Paso_Lista.objects.get(curso=self.curso_a).funcionario
        ausencia = Tipos_Asistencia.objects.create(
            nombre="Ausente",
            cuenta_como_ausencia=True,
        )
        estado_cubre = Estados_Solicitud.objects.create(
            nombre="Aprobada",
            cubre_ausencia=True,
        )
        justificacion = Justificaciones.objects.create(
            alumno=Matricula.objects.get(curso=self.curso_a).alumno,
            funcionario_resuelve=funcionario,
            estado_solicitud=estado_cubre,
            fecha_inicio=datetime.date(2026, 4, 2),
            fecha_fin=datetime.date(2026, 4, 2),
            resumen="Justificación de prueba",
        )
        paso = Paso_Lista.objects.create(
            curso=self.curso_a,
            funcionario=funcionario,
            fecha=datetime.date(2026, 4, 2),
        )
        Asistencia_Alumnos.objects.create(
            alumno=justificacion.alumno,
            paso_lista=paso,
            tipo_asistencia=ausencia,
            justificacion=justificacion,
        )

        respuesta = self.client.get(
            reverse("reportes"),
            {
                "reporte": "planilla",
                "anio": "2026",
                "semestre": "1",
                "curso": str(self.curso_a.pk),
            },
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["filas"][0][-3:], [1, 1, "100.0%"])

    def test_planilla_calcula_asistencia_desde_fecha_de_matricula(self):
        alumno_nuevo = Alumno.objects.create(
            nombre="Nuevo estudiante",
            rut="33333333-3",
        )
        Matricula.objects.create(
            alumno=alumno_nuevo,
            curso=self.curso_a,
            periodo=self.periodo,
            estado_matricula=EstadoMatricula.objects.get(nombre="vigente"),
            fecha_matricula=datetime.date(2026, 4, 2),
        )
        funcionario = Paso_Lista.objects.get(curso=self.curso_a).funcionario
        tipo = Tipos_Asistencia.objects.get(nombre="Presente")
        paso_despues_matricula = Paso_Lista.objects.create(
            curso=self.curso_a,
            funcionario=funcionario,
            fecha=datetime.date(2026, 4, 3),
        )
        Asistencia_Alumnos.objects.create(
            alumno=alumno_nuevo,
            paso_lista=paso_despues_matricula,
            tipo_asistencia=tipo,
        )
        Asistencia_Alumnos.objects.create(
            alumno=alumno_nuevo,
            paso_lista=Paso_Lista.objects.get(
                curso=self.curso_a,
                fecha=datetime.date(2026, 4, 1),
            ),
            tipo_asistencia=tipo,
        )

        media_root = tempfile.mkdtemp()
        try:
            with self.settings(MEDIA_ROOT=media_root):
                respuesta = self.client.post(
                    reverse("generar_reporte"),
                    {
                        "reporte": "planilla",
                        "formato": "Excel",
                        "anio": "2026",
                        "semestre": "1",
                        "curso": str(self.curso_a.pk),
                    },
                )

                self.assertEqual(respuesta.status_code, 200)
                contenido = b"".join(respuesta.streaming_content)
                libro = load_workbook(BytesIO(contenido), read_only=True)
                hoja = libro["IA"]
                self.assertEqual(hoja.max_column, 15)
                self.assertEqual(hoja["M2"].value, "Total Asistencia")
                self.assertEqual(hoja["N2"].value, "Total Licencias")
                self.assertEqual(hoja["O2"].value, "% Asistencia")
                fila_alumno_nuevo = next(
                    fila
                    for fila in range(4, hoja.max_row + 1)
                    if hoja.cell(row=fila, column=4).value == "Nuevo estudiante"
                )
                fila_alumno_existente = next(
                    fila
                    for fila in range(4, hoja.max_row + 1)
                    if hoja.cell(row=fila, column=4).value == "Estudiante"
                )
                self.assertEqual(hoja.cell(row=fila_alumno_nuevo, column=7).value, 1)
                self.assertEqual(hoja.cell(row=fila_alumno_existente, column=13).value, 1)
                self.assertEqual(hoja.cell(row=fila_alumno_existente, column=15).value, 0.5)
                self.assertEqual(hoja.cell(row=fila_alumno_nuevo, column=13).value, 1)
                self.assertEqual(hoja.cell(row=fila_alumno_nuevo, column=15).value, 1)
                self.assertEqual(
                    hoja.cell(row=fila_alumno_nuevo, column=15).number_format,
                    "0.0%",
                )
        finally:
            shutil.rmtree(media_root, ignore_errors=True)

    def test_generar_reporte_mensual_crea_resumen_por_mes(self):
        vista_previa = self.client.get(
            reverse("reportes"),
            {
                "reporte": "mensual",
                "anio": "2026",
                "semestre": "1",
                "curso": str(self.curso_a.pk),
            },
        )
        self.assertEqual(
            vista_previa.context["encabezados"],
            [
                "Mes",
                "Curso",
                "Profesor jefe",
                "Alumnos",
                "Días trabajados",
                "Registros",
                "Ausencias",
                "% asistencia",
            ],
        )
        self.assertEqual(vista_previa.context["filas"][1], [
            "Abril",
            "I°A",
            "Sin asignar",
            1,
            1,
            1,
            0,
            "100.0%",
        ])
        self.assertEqual(vista_previa.context["filas"][0][-1], "")

        media_root = tempfile.mkdtemp()
        try:
            with self.settings(MEDIA_ROOT=media_root):
                respuesta = self.client.post(
                    reverse("generar_reporte"),
                    {
                        "reporte": "mensual",
                        "formato": "Excel",
                        "anio": "2026",
                        "semestre": "1",
                        "curso": str(self.curso_a.pk),
                    },
                )

                self.assertEqual(respuesta.status_code, 200)
                contenido = b"".join(respuesta.streaming_content)
                libro = load_workbook(BytesIO(contenido), read_only=True)
                hoja = libro["Resumen mensual"]
                self.assertEqual(hoja["A3"].value, "Cursos incluidos: 1 de 2 — I°: A")
                self.assertEqual(hoja["A4"].value, "Mes")
                self.assertEqual(hoja["A5"].value, "Marzo")
                self.assertEqual(hoja["A6"].value, "Abril")
                self.assertEqual(hoja["B6"].value, "I°A")
                self.assertEqual(hoja["D6"].value, 1)
                self.assertEqual(hoja["E6"].value, 1)
                self.assertEqual(hoja["F6"].value, 1)
                self.assertEqual(hoja["G6"].value, 0)
                self.assertEqual(hoja["H6"].value, 1)
                self.assertIsNone(hoja["H5"].value)

                reporte = ReporteGenerado.objects.get()
                self.assertEqual(reporte.tipo, "mensual")
                self.assertEqual(reporte.estado, "completado")
        finally:
            shutil.rmtree(media_root, ignore_errors=True)

    def test_generar_reporte_semestral_crea_resumen_por_curso(self):
        vista_previa = self.client.get(
            reverse("reportes"),
            {
                "reporte": "semestral",
                "anio": "2026",
                "semestre": "1",
                "curso": str(self.curso_a.pk),
            },
        )
        self.assertEqual(
            vista_previa.context["encabezados"],
            ["Curso", "Profesor jefe", "Alumnos", "Días trab.", "% asist.", "Estado"],
        )
        self.assertEqual(
            vista_previa.context["filas"][0],
            ["I°A", "Sin asignar", 1, 1, "100.0%", "Óptimo"],
        )

        media_root = tempfile.mkdtemp()
        try:
            with self.settings(MEDIA_ROOT=media_root):
                respuesta = self.client.post(
                    reverse("generar_reporte"),
                    {
                        "reporte": "semestral",
                        "formato": "Excel",
                        "anio": "2026",
                        "semestre": "1",
                        "curso": [
                            str(self.curso_a.pk),
                            str(self.curso_b.pk),
                        ],
                    },
                )

                self.assertEqual(respuesta.status_code, 200)
                contenido = b"".join(respuesta.streaming_content)
                libro = load_workbook(BytesIO(contenido), read_only=True)
                hoja = libro["Resumen semestral"]
                self.assertEqual(hoja["A3"].value, "Cursos incluidos: Todos (2) — I°: A, B")
                self.assertEqual(hoja["A4"].value, "Curso")
                self.assertEqual(hoja["A5"].value, "I°A")
                self.assertEqual(hoja["C5"].value, 1)
                self.assertEqual(hoja["D5"].value, 1)
                self.assertEqual(hoja["E5"].value, 1)
                self.assertEqual(hoja["E5"].number_format, "0.0%")
                self.assertEqual(hoja["F5"].value, "Óptimo")

                reporte = ReporteGenerado.objects.get()
                self.assertEqual(reporte.tipo, "semestral")
                self.assertEqual(reporte.estado, "completado")
                self.assertTrue(reporte.filtros["todos_los_cursos"])
        finally:
            shutil.rmtree(media_root, ignore_errors=True)

# Create your tests here.
