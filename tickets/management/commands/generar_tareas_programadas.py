from django.core.management.base import BaseCommand
from django.utils import timezone

from tickets.services import generar_tareas_programadas


class Command(BaseCommand):
    help = 'Crea los tickets de las tareas programadas cuya proxima ejecucion es hoy o antes.'

    def handle(self, *args, **options):
        creados = generar_tareas_programadas(timezone.localdate())
        for ticket in creados:
            self.stdout.write(f'  {ticket.codigo} - {ticket.titulo}')
        self.stdout.write(self.style.SUCCESS(f'{len(creados)} ticket(s) generado(s).'))
