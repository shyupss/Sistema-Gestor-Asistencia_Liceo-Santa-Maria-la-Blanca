from django.db import models
from academico.models import Alumno, Curso


class Tipos_Asistencia(models.Model):
    nombre = models.CharField(max_length=20, unique=True)
    cuenta_como_ausencia = models.BooleanField(default=False)

    def __str__(self):
        return self.nombre

class Estados_Solicitud(models.Model):
    nombre = models.CharField(max_length=20, unique=True)
    descripcion = models.CharField(max_length=255, blank=True)
    es_estado_final = models.BooleanField(default=False)
    cubre_ausencia = models.BooleanField(default=False)

    def __str__(self):
        return self.nombre


class Paso_Lista(models.Model):
    curso = models.ForeignKey(Curso, on_delete=models.CASCADE)
    funcionario = models.ForeignKey(
        'alertas.Funcionario', on_delete=models.PROTECT, related_name='pasos_lista'
    )
    fecha = models.DateField()
    hora_registro = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            # Un curso solo puede tener un paso de lista por fecha.
            models.UniqueConstraint(
                fields=['curso', 'fecha'],
                name='uq_paso_lista_curso_fecha',
            )
        ]


class Justificaciones(models.Model):
    TIPO_JUSTIFICACION = 'justificacion'
    TIPO_RETIRO = 'retiro'
    TIPOS = (
        (TIPO_JUSTIFICACION, 'Justificación'),
        (TIPO_RETIRO, 'Retiro'),
    )

    alumno = models.ForeignKey(Alumno, on_delete=models.CASCADE)
    tipo = models.CharField(max_length=20, choices=TIPOS, default=TIPO_JUSTIFICACION)
    funcionario_resuelve = models.ForeignKey(
        'alertas.Funcionario',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='justificaciones_resueltas',
    )
    estado_solicitud = models.ForeignKey(Estados_Solicitud, on_delete=models.PROTECT)
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField()
    fecha_registro = models.DateTimeField(auto_now_add=True)
    resumen = models.CharField(max_length=120)
    motivo = models.TextField(blank=True)
    fecha_resolucion = models.DateTimeField(null=True, blank=True)

    @property
    def duracion(self):
        # Se cuentan ambos extremos del rango.
        dias = (self.fecha_fin - self.fecha_inicio).days + 1
        return f'{dias} día' if dias == 1 else f'{dias} días'


class Adjunto_Justificacion(models.Model):
    justificacion = models.ForeignKey(
        Justificaciones,
        on_delete=models.CASCADE,
        related_name='adjuntos',
    )
    archivo = models.FileField(upload_to='justificaciones/%Y/%m/%d/')
    nombre_original = models.CharField(max_length=255)
    fecha_subida = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.nombre_original


class Asistencia_Alumnos(models.Model):
    alumno = models.ForeignKey(Alumno, on_delete=models.CASCADE)
    paso_lista = models.ForeignKey(Paso_Lista, on_delete=models.CASCADE)
    tipo_asistencia = models.ForeignKey(Tipos_Asistencia, on_delete=models.CASCADE)
    justificacion = models.ForeignKey(
        Justificaciones,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='asistencias',
    )

    class Meta:
        constraints = [
            # Evita registrar dos asistencias del mismo alumno en un paso de lista.
            models.UniqueConstraint(
                fields=['paso_lista', 'alumno'],
                name='uq_asistencia_paso_lista_alumno',
            )
        ]