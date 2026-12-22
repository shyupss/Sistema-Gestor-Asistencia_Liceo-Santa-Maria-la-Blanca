"""Formularios de cuentas (Administración → Accesos → Cuentas) y del funcionario con su cuenta."""
from django import forms
from django.db import transaction

from administracion.forms import CHECKBOX_CLASS, SELECT_CLASS, FuncionarioForm
from administracion.services import cuentas as servicio
from alertas.models import Rol


class _RolAsignableField(forms.ModelChoiceField):
    def label_from_instance(self, rol):
        return rol.nombre


class CuentaForm(forms.Form):
    """Elegir el rol de una cuenta (al crearla o al cambiarla)."""

    rol = _RolAsignableField(
        label="Rol", queryset=Rol.objects.none(), empty_label="Elige un rol",
        widget=forms.Select(attrs={"class": SELECT_CLASS}),
        error_messages={
            "required": "Elige un rol.",
            "invalid_choice": "Ese rol no se puede asignar. Elige otro de la lista.",
        },
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["rol"].queryset = servicio.roles_asignables()


class FuncionarioConCuentaForm(FuncionarioForm):
    """Funcionario nuevo y, si se pide, su cuenta de acceso en el mismo paso (todo o nada).

    Solo se ofrece a quien además puede gestionar accesos. Sin rol elegido se usa el rol por defecto del cargo.
    """

    crear_cuenta = forms.BooleanField(
        label="Crear también su cuenta de acceso", required=False,
        widget=forms.CheckboxInput(attrs={"class": CHECKBOX_CLASS}),
    )
    rol = _RolAsignableField(
        label="Rol de la cuenta", required=False, queryset=Rol.objects.none(),
        empty_label="El rol por defecto del cargo",
        widget=forms.Select(attrs={"class": SELECT_CLASS}),
        error_messages={"invalid_choice": "Ese rol no se puede asignar. Elige otro de la lista."},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["rol"].queryset = servicio.roles_asignables()
        self.cuenta = None

    def clean(self):
        datos = super().clean()
        if not datos.get("crear_cuenta"):
            return datos
        if "activo" in datos and not datos["activo"]:
            self.add_error("crear_cuenta", "Un funcionario inactivo no puede tener cuenta: márcalo como activo.")
        if datos.get("rol") is None and datos.get("cargo") is not None:
            rol = servicio.rol_sugerido(datos["cargo"])
            if rol is None:
                self.add_error("rol", "Elige un rol: el cargo no tiene un rol por defecto.")
            datos["rol"] = rol
        return datos

    def save(self, commit=True):
        if not commit or not self.cleaned_data.get("crear_cuenta"):
            return super().save(commit=commit)
        with transaction.atomic():
            funcionario = super().save(commit=True)
            self.cuenta = servicio.crear_cuenta(funcionario, self.cleaned_data["rol"])
        return funcionario


class FuncionarioEdicionForm(FuncionarioForm):
    """Edición de un funcionario sin comprometer los accesos.

    El funcionario de la cuenta de administración del sistema no cambia de RUT, correo ni estado (el sistema lo busca
    por ahí al arrancar), y no se desactiva a quien deja al sistema sin cuentas con «Gestionar accesos».
    """

    def clean(self):
        datos = super().clean()
        funcionario = self.instance
        if funcionario.pk is None:
            return datos
        if servicio.funcionario_del_sistema(funcionario):
            cambio = any(
                campo in datos and datos[campo] != self.initial.get(campo) for campo in ("rut", "email", "activo")
            )
            if cambio:
                raise forms.ValidationError(
                    "El RUT, el correo y el estado del funcionario de la cuenta de administración del sistema "
                    "los mantiene el sistema: no se pueden cambiar."
                )
        elif self.initial.get("activo") and "activo" in datos and not datos["activo"]:
            try:
                servicio.proteger_desactivar_funcionario(funcionario)
            except servicio.CuentaError as error:
                self.add_error("activo", str(error))
        return datos
