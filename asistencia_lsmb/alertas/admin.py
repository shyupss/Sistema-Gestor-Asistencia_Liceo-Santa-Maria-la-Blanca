from django.contrib import admin
from .models import (
    Alerta,
    Cargo,
    ConfigGeneral,
    Cuenta,
    Estado,
    EstadoAlumno,
    EnvioProgramado,
    EstadoNotificaRol,
    Funcionario,
    FuncionarioCurso,
    HistorialEstadoAlumno,
    Notificacion,
    NotificacionCurso,
    Permiso,
    Rol,
    RolPermiso,
)

admin.site.register(Funcionario)
admin.site.register(Estado)
admin.site.register(Alerta)
admin.site.register(EstadoAlumno)
admin.site.register(HistorialEstadoAlumno)
admin.site.register(Rol)
admin.site.register(Permiso)
admin.site.register(RolPermiso)
admin.site.register(FuncionarioCurso)
admin.site.register(EstadoNotificaRol)
admin.site.register(Notificacion)
admin.site.register(EnvioProgramado)
admin.site.register(NotificacionCurso)
admin.site.register(Cuenta)


@admin.register(Cargo)
class CargoAdmin(admin.ModelAdmin):
    list_display = ("nombre", "rol_por_defecto", "puede_ser_profesor_jefe")
    list_filter = ("puede_ser_profesor_jefe",)
    search_fields = ("nombre",)


@admin.register(ConfigGeneral)
class ConfigGeneralAdmin(admin.ModelAdmin):
    """Fila única (id=1): no se puede agregar otra ni borrarla."""

    def has_add_permission(self, request):
        return not ConfigGeneral.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
