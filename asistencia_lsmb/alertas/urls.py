from django.urls import path
from .views import alertas
from .views import campana
from .views import configuracion

urlpatterns = [
    path('', alertas.pagina_alertas, name="alertas"),
    path('configuracion', configuracion.pagina_configuracion, name="alertas_configuracion"),
    path('configuracion/guardar/', configuracion.guardar_configuracion, name="alertas_configuracion_guardar"),
    path('<int:alerta_id>/revisar/', alertas.revisar_alerta, name="alerta_revisar"),
    path('campana/vistas/', campana.campana_marcar_vistas, name="campana_marcar_vistas"),
]