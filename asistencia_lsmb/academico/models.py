import re
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.functions import Trim, Upper

class PeriodoAcademico(models.Model):
    anio = models.SmallIntegerField(unique=True, verbose_name="Año")
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField()

    def __str__(self):
        return str(self.anio)

    class Meta:
        verbose_name_plural = "Periodos Académicos"


class Curso(models.Model):
    periodo = models.ForeignKey(PeriodoAcademico, on_delete=models.CASCADE, related_name='cursos')
    profesor_jefe = models.ForeignKey(
        'alertas.Funcionario',
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True
    )

    nivel = models.IntegerField()
    grupo = models.CharField(max_length=3)

    class Meta:
        constraints = [
            # Evita duplicados aunque el grupo tenga espacios o diferencias de mayúsculas.
            models.UniqueConstraint(
                models.F("periodo"), models.F("nivel"), Upper(Trim("grupo")),
                name="uq_curso_periodo_nivel_grupo",
            ),
        ]

    def clean_fields(self, exclude=None):
        # Normalizar antes de validar longitud y obligatoriedad del grupo.
        if self.grupo is not None:
            self.grupo = self.grupo.strip().upper()
        super().clean_fields(exclude=exclude)

    def clean(self):
        super().clean()

        if self.periodo_id and self.nivel is not None and self.grupo:
            duplicados = Curso.objects.annotate(
                grupo_normalizado=Upper(Trim("grupo")),
            ).filter(
                periodo_id=self.periodo_id,
                nivel=self.nivel,
                grupo_normalizado=self.grupo.strip().upper(),
            )
            if self.pk:
                duplicados = duplicados.exclude(pk=self.pk)
            if duplicados.exists():
                raise ValidationError({
                    "grupo": (
                        f"Ya existe el curso {self.nivel_romano} Medio "
                        f"{self.grupo.strip().upper()} para el período {self.periodo.anio}."
                    ),
                })

        # Validar solo si hay un profesor asignado y un periodo definido
        if self.profesor_jefe_id and self.periodo_id:
            # Buscar otros cursos en el mismo periodo con el mismo profesor
            cursos_duplicados = Curso.objects.filter(
                periodo=self.periodo,
                profesor_jefe=self.profesor_jefe
            )

            # Si estamos editando un curso existente, excluimos ese curso de la búsqueda
            if self.pk:
                cursos_duplicados = cursos_duplicados.exclude(pk=self.pk)
            if cursos_duplicados.exists():
                curso_conflicto = cursos_duplicados.first()
                raise ValidationError({
                    'profesor_jefe': f"El profesor {self.profesor_jefe.nombre} ya está asignado como profesor jefe del curso {curso_conflicto.nivel} {curso_conflicto.grupo}"
                })

    def save(self, *args, **kwargs):
        self.full_clean()  # Llama a clean() antes de guardar
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.nivel} {self.grupo} ({self.periodo.anio})"
    
    @property
    def nivel_romano(self):
        mapa_romanos = {
            1: 'I', 2: 'II', 3: 'III', 4: 'IV'
        }
        # Busca el número en el mapa. Si no lo encuentra, devuelve el número normal.
        return mapa_romanos.get(self.nivel, self.nivel)


class Apoderado(models.Model):
    rut = models.CharField(max_length=15, unique=True)
    nombre = models.CharField(max_length=100)
    telefono = models.CharField(max_length=20, null=True, blank=True)
    email = models.EmailField(max_length=100, null=True, blank=True)

    def __str__(self):
        return f"{self.nombre} - {self.rut}"

def normalizar_rut(rut):
    # Compacta el RUT y vuelve a separar el dígito verificador.
    if not rut:
        return ""
    rut_limpio = re.sub(r'[^0-9kK]', '', str((rut)).upper())
    if len(rut_limpio) > 1:
        return f"{rut_limpio[:-1]}-{rut_limpio[-1]}"
    return rut_limpio


class Alumno(models.Model):
    rut = models.CharField(max_length=15, unique=True)
    nombre = models.CharField(max_length=100)
    telefono = models.CharField(max_length=20, null=True, blank=True)
    email = models.EmailField(max_length=100, null=True, blank=True)
    
    # Declaramos la relación N:M pasando por nuestra tabla intermedia
    apoderados = models.ManyToManyField(Apoderado, through='AlumnoApoderado')

    def clean(self):
        super().clean()
        # Normaliza el RUT antes de guardarlo
        self.rut = normalizar_rut(self.rut)

        # Verifica duplicidad
        query = Alumno.objects.filter(rut=self.rut)
        if self.pk:
            query = query.exclude(pk=self.pk)

        if query.exists():
            raise ValidationError({'rut': 'El RUT ya está registrado para otro alumno.'})

    def save(self, *args, **kwargs):
        self.full_clean()  # Llama a clean() antes de guardar
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.nombre} - {self.rut}"


class AlumnoApoderado(models.Model):
    alumno = models.ForeignKey(Alumno, on_delete=models.CASCADE)
    apoderado = models.ForeignKey(Apoderado, on_delete=models.CASCADE)
    tipo_relacion = models.CharField(max_length=30) # padre, madre, tutor, etc.
    recibe_notificaciones = models.BooleanField(default=False)

    class Meta:
        # Esto reemplaza tu llave primaria compuesta
        unique_together = ('alumno', 'apoderado')
        verbose_name_plural = "Relaciones Alumno-Apoderado"

    def __str__(self):
        return f"{self.apoderado.nombre} ({self.tipo_relacion}) de {self.alumno.nombre}"


class EstadoMatricula(models.Model):
    nombre = models.CharField(max_length=30, unique=True) # vigente, retirado, egresado
    descripcion = models.CharField(max_length=255, null=True, blank=True)

    def __str__(self):
        return self.nombre


class Matricula(models.Model):
    alumno = models.ForeignKey(Alumno, on_delete=models.CASCADE, related_name='matriculas')
    curso = models.ForeignKey(Curso, on_delete=models.CASCADE, related_name='matriculas')
    periodo = models.ForeignKey(PeriodoAcademico, on_delete=models.CASCADE)
    # Si se intenta borrar un estado ("vigente"), PROTECT lo impedirá si hay alumnos usándolo
    estado_matricula = models.ForeignKey(EstadoMatricula, on_delete=models.PROTECT) 
    
    fecha_matricula = models.DateField()
    fecha_termino = models.DateField(null=True, blank=True)

    class Meta:
        # Solo puede existir una matrícula abierta por alumno y periodo.
        constraints = [
            models.UniqueConstraint(
                fields=['alumno', 'periodo'],
                condition=Q(fecha_termino__isnull=True),
                name='uq_matricula_alumno_periodo_vigente'
            )
        ]

    def __str__(self):
        return f"Matrícula: {self.alumno.nombre} - {self.curso}"