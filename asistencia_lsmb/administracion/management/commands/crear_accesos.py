from django.core.management.base import BaseCommand, CommandError

from administracion.services.accesos import AccesosError, crear_accesos, leer_planilla


class Command(BaseCommand):
    help = (
        "Carga inicial de accesos desde la planilla del personal (RUN, DV, nombre, apellidos, función, correo): "
        "crea el cargo, el funcionario y la cuenta de cada persona, con el rol que corresponde a su función. "
        "Sin --aplicar solo informa y no guarda nada. Con --aplicar guarda todo o nada: si alguna fila tiene "
        "problemas, no guarda. Idempotente: lo que ya existe no se modifica. La planilla tiene datos personales: "
        "no la subas al repositorio."
    )

    def add_arguments(self, parser):
        parser.add_argument("planilla", help="Ruta del archivo .xlsx del personal.")
        parser.add_argument("--aplicar", action="store_true", help="Guarda los cambios (por defecto solo informa).")

    def handle(self, *args, **options):
        try:
            resultado = crear_accesos(leer_planilla(options["planilla"]), aplicar=options["aplicar"])
        except AccesosError as exc:
            raise CommandError(str(exc))

        modo = "APLICADO" if resultado.aplicado else "PRUEBA: no se guardó nada"
        self.stdout.write(self.style.MIGRATE_HEADING(f"Carga de accesos ({modo})"))
        self.stdout.write(f"Filas leídas: {resultado.leidas}")
        self.stdout.write("Función en la planilla -> cargo / rol (personas):")
        for (funcion, cargo, rol), cantidad in sorted(resultado.mapeo.items(), key=lambda x: (x[0][2], x[0][0].lower())):
            self.stdout.write(f"  {funcion} -> {cargo} / {rol} ({cantidad})")
        self.stdout.write(f"Funcionarios nuevos: {resultado.funcionarios_nuevos}")
        self.stdout.write(f"Cuentas nuevas: {resultado.cuentas_nuevas}")
        for rol, cantidad in sorted(resultado.cuentas_por_rol.items()):
            self.stdout.write(f"  con rol {rol}: {cantidad}")
        self.stdout.write(f"Ya tenían cuenta (sin cambios): {resultado.ya_existian}")
        self.stdout.write(f"Cargos nuevos: {len(resultado.cargos_nuevos)}")
        self.stdout.write(f"Roles nuevos: {', '.join(resultado.roles_nuevos) or 'ninguno'}")
        for aviso in resultado.avisos:
            self.stdout.write(self.style.WARNING(aviso))
        if resultado.problemas:
            self.stdout.write(self.style.ERROR(f"Filas con problemas ({len(resultado.problemas)}):"))
            for fila, motivo in resultado.problemas:
                self.stdout.write(self.style.ERROR(f"  fila {fila}: {motivo}"))
            if options["aplicar"]:
                raise CommandError("No se guardó nada: corrige esas filas y vuelve a ejecutar.")
        if resultado.aplicado:
            self.stdout.write(self.style.SUCCESS("Listo."))
        else:
            self.stdout.write("Para guardar, repite el comando con --aplicar.")
