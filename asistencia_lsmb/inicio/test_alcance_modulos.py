"""Alcance por curso en Asistencia, Justificaciones, Reportes, Monitoreo y archivos, y matriz de todas las rutas.

`MatrizDeRutasTests` recorre las URL registradas: si alguien agrega una vista que muestra datos de otro curso, o que
se abre sin sesión, falla sin que haya que escribirle una prueba propia.
"""
import datetime
import re
import shutil
import tempfile
from unittest import mock

from django.core.files.base import ContentFile
from django.test import Client, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, reverse
from django.utils import timezone

from academico.models import Matricula, PeriodoAcademico
from academico.test_alcance_vistas import BaseVistasConAlcance
from alertas.services import ver_como
from alertas.models import Alerta, Estado, EstadoAlumno, HistorialEstadoAlumno, Permiso, RolPermiso
from asistencia.models import (
    Adjunto_Justificacion,
    Asistencia_Alumnos,
    Estados_Solicitud,
    Justificaciones,
    Paso_Lista,
    Tipos_Asistencia,
)
from reportes.models import ReporteGenerado

HOY = timezone.localdate()
AJENO = "Omega Ajeno"
PROPIO = "Zeta Propio"
SIN_ARCHIVOS_DE_MANIFIESTO = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=SIN_ARCHIVOS_DE_MANIFIESTO)
class BaseModulos(BaseVistasConAlcance):
    """1°A (jefe_a, alumno Zeta) y 2°B (jefe_b, alumno Omega), con asistencia, alerta, solicitud y reporte cada uno."""

    def setUp(self):
        super().setUp()
        carpeta = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        ajuste = override_settings(MEDIA_ROOT=carpeta)
        ajuste.enable()
        self.addCleanup(ajuste.disable)

        # El año completo, para que las pruebas valgan cualquier día.
        inicio = datetime.date(HOY.year, 1, 1)
        PeriodoAcademico.objects.filter(pk=self.periodo.pk).update(fecha_inicio=inicio)
        self.periodo.refresh_from_db()
        Matricula.objects.update(fecha_matricula=inicio)

        permiso = Permiso.objects.get_or_create(codigo="revisar_alertas", defaults={"nombre": "Revisar alertas"})[0]
        for rol in (self.rol_seleccionados, self.rol_todos):
            RolPermiso.objects.create(rol=rol, permiso=permiso)

        self.ausente = Tipos_Asistencia.objects.get_or_create(
            nombre="ausente", defaults={"cuenta_como_ausencia": True})[0]
        self.presente = Tipos_Asistencia.objects.get_or_create(
            nombre="presente", defaults={"cuenta_como_ausencia": False})[0]
        self.pendiente = Estados_Solicitud.objects.get_or_create(nombre="pendiente")[0]
        self.aceptada = Estados_Solicitud.objects.get_or_create(
            nombre="aceptada", defaults={"es_estado_final": True, "cubre_ausencia": True})[0]
        self.rechazada = Estados_Solicitud.objects.get_or_create(
            nombre="rechazada", defaults={"es_estado_final": True})[0]
        self.critico = Estado.objects.get_or_create(
            nombre="Nivel de prueba", defaults={"umbral_minimo": 1, "es_no_ideal": True})[0]

        # 1°A asistió y 2°B faltó: el porcentaje delata de qué cursos salió el cálculo.
        self.solicitud_propia, self.adjunto_propio = self.datos(self.propio, self.curso_a, self.jefe_a, self.presente)
        self.solicitud_ajena, self.adjunto_ajeno = self.datos(self.ajeno, self.curso_b, self.jefe_b, self.ausente)
        self.reporte_a = self.reporte(self.curso_a, generado_por=self.jefe_a)
        self.reporte_b = self.reporte(self.curso_b, generado_por=self.jefe_b)
        self.reporte_ab = self.reporte(
            self.curso_a, self.curso_b, generado_por=self.todos)

    def datos(self, alumno, curso, funcionario, tipo):
        paso = Paso_Lista.objects.create(curso=curso, funcionario=funcionario, fecha=HOY)
        Asistencia_Alumnos.objects.create(alumno=alumno, paso_lista=paso, tipo_asistencia=tipo)
        EstadoAlumno.objects.update_or_create(
            alumno=alumno, periodo=self.periodo, defaults={"estado": self.critico, "porcentaje_asistencia": 50})
        HistorialEstadoAlumno.objects.create(alumno=alumno, periodo=self.periodo, estado_nuevo=self.critico)
        Alerta.objects.filter(alumno=alumno).delete()
        Alerta.objects.create(alumno=alumno, periodo=self.periodo, estado=self.critico)
        solicitud = Justificaciones.objects.create(
            alumno=alumno, estado_solicitud=self.pendiente, fecha_inicio=HOY, fecha_fin=HOY, resumen="Resumen",
        )
        adjunto = Adjunto_Justificacion(justificacion=solicitud, nombre_original="certificado.pdf")
        adjunto.archivo.save("certificado.pdf", ContentFile(b"%PDF " + alumno.nombre.encode()))
        return solicitud, adjunto

    def reporte(self, *cursos, generado_por=None):
        reporte = ReporteGenerado(
            nombre="Reporte", tipo="planilla", periodo=self.periodo, semestre="3", estado="completado",
            cursos_ids=[curso.pk for curso in cursos], generado_por=generado_por,
        )
        reporte.archivo.save("reporte.xlsx", ContentFile(b"xlsx"))
        return reporte

    def get(self, funcionario, url_nombre, datos=None):
        return self.cliente(funcionario).get(reverse(url_nombre), datos or {})


class AsistenciaTests(BaseModulos):
    def test_la_lista_y_los_totales_son_del_alcance(self):
        contexto = self.get(self.jefe_a, "asistencia").context
        self.assertEqual([c.pk for c in contexto["page_obj"]], [self.curso_a.pk])
        self.assertEqual((contexto["total_cursos_periodo"], contexto["total_cursos_registrados"]), (1, 1))
        contexto = self.get(self.todos, "asistencia").context
        self.assertEqual((contexto["total_cursos_periodo"], contexto["total_cursos_registrados"]), (3, 2))

    def test_sin_cursos_no_falla(self):
        self.assertEqual(self.get(self.sin_curso, "asistencia").context["total_cursos_periodo"], 0)

    def test_registrar_ofrece_solo_los_cursos_del_alcance(self):
        self.assertEqual(list(self.get(self.jefe_a, "registrar_asistencia").context["cursos"]), [self.curso_a])
        self.assertEqual(len(self.get(self.todos, "registrar_asistencia").context["cursos"]), 3)

    def test_registrar_no_abre_un_curso_ajeno(self):
        self.assertEqual(self.get(self.jefe_a, "registrar_asistencia", {"curso": self.curso_a.pk}).status_code, 200)
        self.assertEqual(self.get(self.jefe_a, "registrar_asistencia", {"curso": self.curso_b.pk}).status_code, 404)
        self.assertEqual(self.get(self.todos, "registrar_asistencia", {"curso": self.curso_b.pk}).status_code, 200)

    def guardar(self, funcionario, curso):
        with mock.patch("asistencia.views.asistencia_registro.validar_dia_asistencia"):
            return self.cliente(funcionario).post(
                reverse("registrar_asistencia"), {"curso": curso.pk, "fecha": HOY.isoformat()})

    def test_no_se_puede_pasar_lista_a_un_curso_ajeno(self):
        Paso_Lista.objects.all().delete()
        self.assertEqual(self.guardar(self.jefe_a, self.curso_b).status_code, 404)
        self.assertFalse(Paso_Lista.objects.exists())
        self.assertEqual(self.guardar(self.jefe_a, self.curso_a).status_code, 302)
        self.assertEqual(Paso_Lista.objects.get().funcionario, self.jefe_a)


class JustificacionesTests(BaseModulos):
    def alumnos_en(self, funcionario, **datos):
        contexto = self.get(funcionario, "justificaciones", datos).context
        return {t["justificacion"].alumno_id for t in contexto["tarjetas"]}, contexto

    def test_la_lista_y_los_contadores_son_del_alcance(self):
        ids, contexto = self.alumnos_en(self.jefe_a)
        self.assertEqual(ids, {self.propio.pk})
        self.assertEqual((contexto["total"], contexto["pendientes_count"]), (1, 1))
        ids, contexto = self.alumnos_en(self.todos)
        self.assertEqual(ids, {self.propio.pk, self.ajeno.pk})
        self.assertEqual(contexto["pendientes_count"], 2)

    def test_los_contadores_de_resueltas_tambien(self):
        rechazada = self.rechazada
        for estado, clave in ((self.aceptada, "aceptadas_count"), (rechazada, "rechazadas_count")):
            Justificaciones.objects.update(estado_solicitud=estado)
            self.assertEqual(self.alumnos_en(self.jefe_a)[1][clave], 1)
            self.assertEqual(self.alumnos_en(self.todos)[1][clave], 2)

    def test_buscar_no_amplia_el_alcance_y_sin_cursos_esta_vacia(self):
        self.assertEqual(self.alumnos_en(self.jefe_a, q="Omega")[0], set())
        self.assertEqual(self.alumnos_en(self.sin_curso)[0], set())

    def test_la_ficha_ajena_responde_404(self):
        for funcionario, solicitud, esperado in (
            (self.jefe_a, self.solicitud_propia, 200), (self.jefe_a, self.solicitud_ajena, 404),
            (self.todos, self.solicitud_ajena, 200),
        ):
            respuesta = self.get(funcionario, "justificaciones_ficha", {"id": solicitud.pk})
            self.assertEqual(respuesta.status_code, esperado)

    def test_no_se_puede_resolver_una_solicitud_ajena(self):
        def aceptar(solicitud):
            url = f"{reverse('justificaciones_ficha')}?id={solicitud.pk}"
            respuesta = self.cliente(self.jefe_a).post(url, {"accion": "aceptar"})
            solicitud.refresh_from_db()
            return respuesta.status_code, solicitud.estado_solicitud

        self.assertEqual(aceptar(self.solicitud_ajena), (404, self.pendiente))
        self.assertEqual(aceptar(self.solicitud_propia), (302, self.aceptada))

    def test_resolver_guarda_quien_lo_hizo_y_no_se_puede_pisar(self):
        url = f"{reverse('justificaciones_ficha')}?id={self.solicitud_propia.pk}"
        for accion in ("aceptar", "rechazar"):
            with self.subTest(accion=accion):
                Justificaciones.objects.update(
                    estado_solicitud=self.pendiente, funcionario_resuelve=None, fecha_resolucion=None)
                self.cliente(self.jefe_a).post(url, {"accion": accion})
                self.solicitud_propia.refresh_from_db()
                self.assertEqual(self.solicitud_propia.funcionario_resuelve, self.jefe_a)
        Estados_Solicitud.objects.filter(nombre="rechazada").update(es_estado_final=True)
        self.cliente(self.todos).post(url, {"accion": "aceptar"})
        self.solicitud_propia.refresh_from_db()
        self.assertEqual(self.solicitud_propia.funcionario_resuelve, self.jefe_a)
        self.assertContains(self.cliente(self.jefe_a).get(url), self.jefe_a.nombre)
        eventos = self.get(self.todos, "monitoreo").context["actividad_reciente"]
        self.assertIn(self.jefe_a.nombre, {e["autor"] for e in eventos if e["tipo"] == "justificacion.rechazada"})

    def test_el_formulario_ofrece_solo_alumnos_del_alcance(self):
        contexto = self.get(self.jefe_a, "justificaciones_formulario", {"tipo": "justificacion"}).context
        self.assertEqual([a.pk for a in contexto["estudiantes_disponibles"]], [self.propio.pk])

    def test_no_se_puede_registrar_para_un_alumno_ajeno(self):
        cliente = self.cliente(self.jefe_a)
        url = f"{reverse('justificaciones_formulario')}?tipo=justificacion"
        datos = {"tipo": "justificacion", "fecha_inicio": HOY.isoformat(), "fecha_fin": HOY.isoformat(), "resumen": "x"}
        antes = Justificaciones.objects.count()
        for quien in ({"estudiante_id": self.ajeno.pk}, {"busqueda_estudiante": AJENO},
                      {"busqueda_estudiante": self.ajeno.rut}, {"busqueda_estudiante": "Omega"}):
            with self.subTest(quien=quien):
                self.assertEqual(cliente.post(url, {**datos, **quien}).status_code, 200)
                self.assertEqual(Justificaciones.objects.count(), antes)
        self.assertEqual(cliente.post(url, {**datos, "estudiante_id": self.propio.pk}).status_code, 302)
        self.assertEqual(Justificaciones.objects.count(), antes + 1)


class ReportesTests(BaseModulos):
    def generar(self, funcionario, *cursos, tipo="planilla"):
        return self.cliente(funcionario).post(
            reverse("generar_reporte"), {"reporte": tipo, "curso": [curso.pk for curso in cursos]})

    def test_cursos_y_vista_previa_son_del_alcance(self):
        contexto = self.get(self.jefe_a, "reportes").context
        self.assertEqual([c.pk for c in contexto["cursos"]], [self.curso_a.pk])
        self.assertIn(("Asistencia general", "100.0%"), contexto["indicadores"])
        self.assertEqual(len(self.get(self.todos, "reportes").context["cursos"]), 3)

    def test_pedir_un_curso_ajeno_en_la_url_no_lo_muestra(self):
        contexto = self.get(self.jefe_a, "reportes", {"curso": self.curso_b.pk}).context
        self.assertEqual([c.pk for c in contexto["cursos_seleccionados"]], [self.curso_a.pk])

    def test_generar_con_un_curso_ajeno_responde_404_y_no_deja_registro(self):
        antes = ReporteGenerado.objects.count()
        self.assertEqual(self.generar(self.jefe_a, self.curso_b).status_code, 404)
        self.assertEqual(self.generar(self.jefe_a, self.curso_a, self.curso_b).status_code, 404)
        self.assertEqual(ReporteGenerado.objects.count(), antes)

    def test_generar_deja_el_alcance_real_en_el_historial(self):
        for tipo in ("planilla", "mensual", "semestral"):
            respuesta = self.generar(self.jefe_a, tipo=tipo)  # sin elegir cursos: todos los que ve
            self.assertEqual(respuesta.status_code, 200)
            b"".join(respuesta.streaming_content)
            reporte = ReporteGenerado.objects.order_by("-pk").first()
            self.assertEqual(reporte.cursos_ids, [self.curso_a.pk])
            self.assertEqual(reporte.generado_por, self.jefe_a)
            self.assertFalse(reporte.filtros["todos_los_cursos"])
            self.assertEqual(reporte.filtros["cursos_total"], 3)

    def test_sin_cursos_no_genera(self):
        self.assertEqual(self.get(self.sin_curso, "reportes").status_code, 200)
        self.assertEqual(self.generar(self.sin_curso).status_code, 400)

    def test_el_historial_solo_trae_reportes_enteramente_dentro_del_alcance(self):
        def historial(funcionario):
            return {r.pk for r in self.get(funcionario, "reportes").context["reportes_generados"]}

        sin_detalle = self.reporte()
        self.assertEqual(historial(self.jefe_a), {self.reporte_a.pk})
        self.assertEqual(historial(self.jefe_b), {self.reporte_b.pk})
        self.assertEqual(historial(self.sin_curso), set())
        self.assertEqual(historial(self.todos), {self.reporte_ab.pk})

    def test_ver_como_muestra_los_reportes_propios_dentro_de_los_cursos_simulados(self):
        permiso, _ = Permiso.objects.get_or_create(codigo="ver_como_otro_rol", defaults={"nombre": "Ver como"})
        RolPermiso.objects.create(rol=self.todos.cuenta.rol, permiso=permiso)
        propio = self.reporte(self.curso_a, generado_por=self.todos)
        cliente = self.cliente(self.todos)
        sesion = cliente.session
        sesion[ver_como.CLAVE_SESION] = {"rol_id": self.jefe_a.cuenta.rol_id, "cursos": [self.curso_a.pk]}
        sesion.save()
        respuesta = cliente.get(reverse("reportes"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual({r.pk for r in respuesta.context["reportes_generados"]}, {propio.pk})
        self.assertEqual(cliente.get(propio.archivo.url).status_code, 200)
        self.assertEqual(cliente.get(self.reporte_ab.archivo.url).status_code, 404)


class ArchivosTests(BaseModulos):
    def status(self, funcionario, archivo):
        return self.cliente(funcionario).get(archivo.url).status_code

    def test_adjuntos_de_justificaciones(self):
        self.assertEqual(self.status(self.jefe_a, self.adjunto_propio.archivo), 200)
        self.assertEqual(self.status(self.jefe_a, self.adjunto_ajeno.archivo), 404)
        self.assertEqual(self.status(self.todos, self.adjunto_ajeno.archivo), 200)

    def test_reportes(self):
        self.assertEqual(self.status(self.jefe_a, self.reporte_a.archivo), 200)
        self.assertEqual(self.status(self.jefe_a, self.reporte_b.archivo), 404)
        self.assertEqual(self.status(self.jefe_a, self.reporte_ab.archivo), 404)
        self.assertEqual(self.status(self.todos, self.reporte_a.archivo), 404)
        self.assertEqual(self.status(self.todos, self.reporte_ab.archivo), 200)

    def test_sin_sesion_redirige_al_login(self):
        respuesta = Client().get(self.adjunto_propio.archivo.url)
        self.assertEqual(respuesta.status_code, 302)
        self.assertTrue(respuesta["Location"].startswith("/?next="))

    def test_rutas_desconocidas_o_archivos_borrados_responden_404(self):
        cliente = self.cliente(self.todos)
        self.assertEqual(cliente.get("/media/no/existe.pdf").status_code, 404)
        self.assertEqual(cliente.get("/media/../project/settings.py").status_code, 404)
        self.adjunto_propio.archivo.storage.delete(self.adjunto_propio.archivo.name)
        self.assertEqual(cliente.get(self.adjunto_propio.archivo.url).status_code, 404)

    def test_un_html_subido_se_descarga_y_un_pdf_se_abre(self):
        cliente = self.cliente(self.todos)
        self.assertNotIn("attachment", cliente.get(self.adjunto_propio.archivo.url).get("Content-Disposition", ""))
        adjunto = Adjunto_Justificacion(justificacion=self.solicitud_propia, nombre_original="x.html")
        adjunto.archivo.save("x.html", ContentFile(b"<script>1</script>"))
        respuesta = cliente.get(adjunto.archivo.url)
        self.assertIn("attachment", respuesta["Content-Disposition"])
        self.assertEqual(respuesta["Cache-Control"], "private, no-store")


class MonitoreoTests(BaseModulos):
    def contexto(self, funcionario, **datos):
        respuesta = self.get(funcionario, "monitoreo", datos)
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.context

    def test_asistencia_general_y_evolucion(self):
        for funcionario, esperado in ((self.jefe_a, 100), (self.jefe_b, 0), (self.todos, 50)):
            contexto = self.contexto(funcionario, evo_mes=HOY.month)
            self.assertEqual(contexto["asistencia_general"]["porcentaje"], esperado)
            self.assertEqual(contexto["evolucion_asistencia"]["valores"][-1], esperado)
            self.assertEqual(contexto["evolucion_asistencia"]["detalle_mes"]["valores"][HOY.day - 1], esperado)

    def test_cursos_y_ranking(self):
        contexto = self.contexto(self.jefe_a)
        self.assertEqual([c["curso"] for c in contexto["asistencia_por_curso"]], ["I°A"])
        self.assertEqual(contexto["alertas_por_curso"]["labels"], ["I°A"])
        self.assertEqual(contexto["cursos_disponibles"], ["Asistencia General", "I°A"])
        self.assertEqual([c["id"] for c in contexto["filtros_monitoreo"]["cursos"]], [self.curso_a.pk])
        self.assertEqual([a["alumno"] for a in contexto["ranking_alertas"]], [PROPIO])
        self.assertEqual([a["alumno"] for a in contexto["alertas_recientes"]], [PROPIO])
        self.assertEqual(contexto["cursos_pendientes"], [])
        contexto = self.contexto(self.todos)
        self.assertEqual({a["alumno"] for a in contexto["ranking_alertas"]}, {PROPIO, AJENO})
        self.assertEqual(len(contexto["cursos_pendientes"]), 1)  # 3°C, sin pasar lista

    def test_el_ranking_no_se_queda_corto_por_alumnos_ajenos(self):
        # Doce alumnos ajenos con más alertas no deben ocupar los cinco lugares y dejar vacío el del profesor.
        for numero in range(12):
            alumno = self.alumno(f"Relleno {numero}", self.curso_b)
            EstadoAlumno.objects.create(
                alumno=alumno, periodo=self.periodo, estado=self.critico, porcentaje_asistencia=1)
            Alerta.objects.create(alumno=alumno, periodo=self.periodo, estado=self.critico)
        contexto = self.contexto(self.jefe_a)
        self.assertEqual([a["alumno"] for a in contexto["ranking_alertas"]], [PROPIO])
        self.assertEqual([a["alumno"] for a in contexto["alertas_recientes"]], [PROPIO])
        Alerta.objects.filter(alumno=self.propio).delete()  # empatado en alertas, y los ajenos con peor asistencia
        self.assertEqual([a["alumno"] for a in self.contexto(self.jefe_a)["ranking_alertas"]], [PROPIO])

    def test_alertas_por_nivel_y_tendencia(self):
        def total(contexto):
            return contexto["tendencia_alertas"]["valores"][-1]

        self.assertEqual((total(self.contexto(self.jefe_a)), total(self.contexto(self.todos))), (1, 2))
        self.assertNotEqual(
            str(self.contexto(self.jefe_a)["alertas_por_nivel"]), str(self.contexto(self.todos)["alertas_por_nivel"]))

    def test_justificaciones_y_actividad(self):
        contexto = self.contexto(self.jefe_a)
        self.assertEqual([j["alumno"] for j in contexto["justificaciones_pendientes"]], [PROPIO])
        self.assertEqual({e.get("alumno") for e in contexto["actividad_reciente"]}, {PROPIO, None})
        self.assertEqual({e["curso"] for e in contexto["actividad_reciente"]}, {"I° Medio A"})
        self.assertIn(AJENO, {e.get("alumno") for e in self.contexto(self.todos)["actividad_reciente"]})

    def test_filtrar_por_un_curso_ajeno_no_muestra_nada_de_el(self):
        b = self.curso_b.pk
        contexto = self.contexto(self.jefe_a, ag_curso=b, evo_curso=b, apn_curso=b, ten_curso=b, just_curso=b, act_curso=b)
        self.assertEqual(contexto["asistencia_general"]["total_registros"], 0)
        self.assertNotIn("II°", contexto["asistencia_general"]["periodo"])
        self.assertEqual(contexto["justificaciones_pendientes"], [])
        self.assertEqual(contexto["actividad_reciente"], [])
        self.assertEqual(sum(contexto["tendencia_alertas"]["valores"]), 0)

    def test_sin_cursos_y_sin_periodo_no_muestra_nada(self):
        contexto = self.contexto(self.sin_curso)
        self.assertEqual((contexto["asistencia_por_curso"], contexto["actividad_reciente"]), ([], []))
        PeriodoAcademico.objects.filter(pk=self.periodo.pk).update(anio=HOY.year - 1)
        contexto = self.contexto(self.jefe_a)
        self.assertEqual((contexto["justificaciones_pendientes"], contexto["actividad_reciente"]), ([], []))
        self.assertTrue(self.contexto(self.todos)["justificaciones_pendientes"])


class MatrizDeRutasTests(BaseModulos):
    """Todas las rutas registradas, con los ids y parámetros del curso ajeno."""

    PUBLICAS = {"login", "google_login", "google_callback"}
    MARCAS_AJENAS = (AJENO, "II°B", "II° B", "II° Medio B", "II° medio B", "II Medio B")

    def rutas(self, patrones=None, prefijo="/"):
        for patron in get_resolver().url_patterns if patrones is None else patrones:
            trozo = prefijo + str(patron.pattern)
            if isinstance(patron, URLResolver):
                if not trozo.startswith("/admin/"):
                    yield from self.rutas(patron.url_patterns, trozo)
            elif isinstance(patron, URLPattern):
                yield patron.name, self.concretar(trozo)

    def concretar(self, ruta):
        ids = {"alumno_id": self.ajeno.pk, "curso_id": self.curso_b.pk, "ruta": self.adjunto_ajeno.archivo.name}
        return re.sub(r"<(?:\w+:)?(\w+)>", lambda m: str(ids.get(m.group(1), 1)), ruta)

    def parametros(self):
        b = self.curso_b.pk
        yield {}
        yield {"curso": b, "id": self.solicitud_ajena.pk, "tipo": "justificacion", "q": "Omega", "ag_curso": b}

    def test_sin_sesion_ninguna_ruta_entrega_contenido(self):
        cliente = Client()
        revisadas = 0
        for nombre, ruta in self.rutas():
            if nombre in self.PUBLICAS:
                continue
            for metodo in (cliente.get, cliente.post):
                with self.subTest(ruta=ruta, metodo=metodo.__name__):
                    self.assertIn(metodo(ruta).status_code, {302, 401, 404, 405})
                    revisadas += 1
        self.assertGreater(revisadas, 60)

    def test_un_profesor_no_ve_nada_del_curso_ajeno_en_ninguna_ruta(self):
        for quien, funcionario in (("jefe de otro curso", self.jefe_a), ("profesor sin curso", self.sin_curso)):
            cliente = self.cliente(funcionario)
            for _, ruta in self.rutas():
                for datos in self.parametros():
                    with self.subTest(quien=quien, ruta=ruta, datos=datos):
                        respuesta = cliente.get(ruta, datos)
                        self.assertLess(respuesta.status_code, 500)
                        if respuesta.status_code != 200 or respuesta.streaming:
                            self.assertNotEqual((respuesta.status_code, respuesta.streaming), (200, True))
                            continue
                        html = respuesta.content.decode()
                        for marca in self.MARCAS_AJENAS:
                            self.assertNotIn(marca, html)

    def test_el_rol_todos_si_lo_ve_asi_que_las_marcas_sirven(self):
        cliente = self.cliente(self.todos)
        con_marca = {
            nombre for nombre, ruta in self.rutas()
            for respuesta in [cliente.get(ruta)]
            if respuesta.status_code == 200 and not respuesta.streaming
            and any(marca in respuesta.content.decode() for marca in self.MARCAS_AJENAS)
        }
        self.assertLessEqual(
            {"alumnos", "perfil_alumno", "perfil_curso", "justificaciones", "reportes", "monitoreo", "alertas"}, con_marca)
