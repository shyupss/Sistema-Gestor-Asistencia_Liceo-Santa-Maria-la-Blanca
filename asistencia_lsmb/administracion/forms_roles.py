"""Formulario de roles (Administración → Accesos → Roles)."""
from django import forms

from administracion.forms import INPUT_CLASS
from administracion.services import roles as servicio
from alertas.models import Estado, Permiso, Rol, RolPermiso
from alertas.services.alertas_service import PERMISO_REVISAR_ALERTAS


class RolForm(forms.Form):
    nombre = forms.CharField(
        label="Nombre del rol", max_length=50,
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "Ej: Orientadora"}),
        error_messages={"required": "Escribe el nombre del rol."},
    )
    descripcion = forms.CharField(
        label="Descripción", max_length=255, required=False,
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "Para qué sirve este rol (opcional)"}),
    )
    alcance = forms.ChoiceField(
        label="Cursos que ve", choices=Rol.ALCANCES, initial=Rol.ALCANCE_SELECCIONADOS,
        error_messages={"required": "Elige qué cursos ve el rol."},
    )
    recibe_todos = forms.BooleanField(label="Recibe el aviso de todos los cursos con alertas", required=False)
    permisos = forms.ModelMultipleChoiceField(queryset=Permiso.objects.all(), required=False)
    niveles_correo = forms.ModelMultipleChoiceField(queryset=Estado.objects.filter(es_no_ideal=True), required=False)

    def __init__(self, *args, rol=None, **kwargs):
        self.rol = rol
        if rol is not None and "initial" not in kwargs:
            kwargs["initial"] = servicio.datos_iniciales(rol)
        super().__init__(*args, **kwargs)

    def clean_nombre(self):
        nombre = " ".join(self.cleaned_data["nombre"].split())
        if not nombre:
            raise forms.ValidationError("Escribe el nombre del rol.")
        otros = Rol.objects.filter(nombre__iexact=nombre)
        if self.rol is not None:
            otros = otros.exclude(pk=self.rol.pk)
        if otros.exists():
            raise forms.ValidationError("Ya existe un rol con ese nombre.")
        if servicio.es_rol_del_sistema(Rol(nombre=nombre)):
            raise forms.ValidationError("Ese nombre lo reserva el sistema.")
        return nombre

    def clean(self):
        datos = super().clean()
        permisos = datos.get("permisos")
        niveles = datos.get("niveles_correo")
        if permisos is None or niveles is None:
            return datos
        recibe_correo = bool(datos.get("recibe_todos")) or bool(niveles)
        if recibe_correo and PERMISO_REVISAR_ALERTAS not in {permiso.codigo for permiso in permisos}:
            self.add_error(
                "permisos",
                "Para recibir correos de alertas el rol necesita el permiso «Revisar alertas»: márcalo o quita los avisos.",
            )
        if servicio.dejaria_sin_gestores(self.rol, {permiso.pk for permiso in permisos}):
            self.add_error(
                "permisos",
                "No se puede quitar «Gestionar accesos» a este rol: sería el último con ese permiso y nadie podría "
                "volver a administrar los accesos.",
            )
        return datos

    def datos_para_guardar(self):
        """Los argumentos de `servicio.guardar_rol` (solo tras `is_valid()`)."""
        datos = self.cleaned_data
        return {
            "nombre": datos["nombre"],
            "descripcion": datos["descripcion"].strip(),
            "alcance": datos["alcance"],
            "recibe_todos": datos["recibe_todos"],
            "permisos": list(datos["permisos"]),
            "niveles_correo": list(datos["niveles_correo"]),
        }
