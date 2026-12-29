"""
URL configuration for project project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import include, path
from inicio import views as inicio_views
from inicio.archivos import descargar_archivo
from academico import views as academico_views
from academico import perfiles_views
from alertas.views import ver_como as ver_como_views

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', inicio_views.pagina_login, name='login'),
    path('oauth/google/', inicio_views.iniciar_login_google, name='google_login'),
    path('oauth/google/callback/', inicio_views.callback_google, name='google_callback'),
    path('logout/', inicio_views.cerrar_sesion, name='logout'),
    path('ver-como/', ver_como_views.pagina_ver_como, name='ver_como'),
    path('ver-como/salir/', ver_como_views.salir_ver_como, name='ver_como_salir'),
    path('alumnos/', academico_views.pagina_alumnos, name = 'alumnos'),
    path('alumnos/<int:alumno_id>/', perfiles_views.perfil_alumno, name='perfil_alumno'),
    path('cursos/', academico_views.pagina_cursos, name= 'cursos'),
    path('cursos/<int:curso_id>/', perfiles_views.perfil_curso, name='perfil_curso'),
    path("asistencia/", include("asistencia.urls")),
    path('reportes/', include("reportes.urls")),
    path('monitoreo/', include("monitoreo.urls")),
    path('alertas/', include("alertas.urls")),
    path('administracion/', include("administracion.urls")),
    # Archivos subidos: con sesión y dentro del alcance, igual en desarrollo y en producción.
    path('media/<path:ruta>', descargar_archivo, name='descargar_archivo'),
]
