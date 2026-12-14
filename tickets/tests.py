from datetime import date, timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .forms import TicketPublicoForm
from .models import (
    Agente,
    AreaSolicitante,
    Categoria,
    Escalamiento,
    HistorialEstado,
    Prioridad,
    Proveedor,
    Proyecto,
    TareaProgramada,
    Ticket,
)
from .services import (
    calcular_kpis_mes,
    escalar_ticket,
    generar_tareas_programadas,
    registrar_respuesta_escalamiento,
    siguiente_fecha,
    tiempo_habil_resolucion,
)

F = TareaProgramada.Frecuencia

# En tests no hay collectstatic: el storage con manifest de whitenoise fallaria al renderizar.
SIN_MANIFEST = override_settings(
    STORAGES={
        **settings.STORAGES,
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    }
)


class BaseTicketsTest(TestCase):
    """Los catalogos (prioridades, categorias, areas) vienen de la migracion 0002."""

    def setUp(self):
        self.usuario = User.objects.create_user('agente', password='clave-segura-123')
        self.agente = Agente.objects.create(usuario=self.usuario)
        self.categoria = Categoria.objects.get(nombre='Software')
        self.area = AreaSolicitante.objects.get(nombre='Operaciones')
        self.media = Prioridad.objects.get(nombre='Media')

    def crear_ticket(self, **kwargs):
        datos = {
            'tipo_solicitud': Ticket.TipoSolicitud.INCIDENCIA,
            'titulo': 'Algo',
            'descripcion': 'Algo paso',
            'categoria': self.categoria,
            'area_solicitante': self.area,
            'prioridad': self.media,
            'solicitante_nombre': 'Ana',
            'solicitante_email': 'ana@example.com',
        }
        datos.update(kwargs)
        return Ticket.objects.create(**datos)


class SiguienteFechaTests(TestCase):
    def test_frecuencias(self):
        base = date(2026, 3, 10)
        self.assertEqual(siguiente_fecha(base, F.DIARIA), date(2026, 3, 11))
        self.assertEqual(siguiente_fecha(base, F.SEMANAL), date(2026, 3, 17))
        self.assertEqual(siguiente_fecha(base, F.MENSUAL), date(2026, 4, 10))
        self.assertEqual(siguiente_fecha(base, F.TRIMESTRAL), date(2026, 6, 10))
        self.assertEqual(siguiente_fecha(base, F.ANUAL), date(2027, 3, 10))

    def test_fin_de_mes_se_ajusta(self):
        self.assertEqual(siguiente_fecha(date(2026, 1, 31), F.MENSUAL), date(2026, 2, 28))
        self.assertEqual(siguiente_fecha(date(2028, 1, 31), F.MENSUAL), date(2028, 2, 29))
        self.assertEqual(siguiente_fecha(date(2026, 11, 30), F.TRIMESTRAL), date(2027, 2, 28))


class GenerarTareasProgramadasTests(BaseTicketsTest):
    def setUp(self):
        super().setUp()
        self.hoy = date(2026, 12, 14)
        self.tarea = TareaProgramada.objects.create(
            titulo='Revisar respaldos',
            categoria=self.categoria,
            prioridad=self.media,
            agente_asignado=self.agente,
            frecuencia=F.SEMANAL,
            proxima_ejecucion=self.hoy,
            dias_para_completar=2,
        )

    def test_crea_ticket_y_avanza_fecha(self):
        creados = generar_tareas_programadas(self.hoy)

        self.assertEqual(len(creados), 1)
        ticket = creados[0]
        self.assertEqual(ticket.tipo_solicitud, Ticket.TipoSolicitud.TAREA_PROGRAMADA)
        self.assertEqual(ticket.origen, Ticket.Origen.INTERNO)
        self.assertEqual(ticket.estado, Ticket.Estado.ASIGNADO)
        self.assertEqual(ticket.agente_asignado, self.agente)
        self.assertEqual(ticket.fecha_compromiso, self.hoy + timedelta(days=2))
        self.assertEqual(ticket.tarea_programada, self.tarea)
        self.assertTrue(ticket.historial_estados.exists())
        self.tarea.refresh_from_db()
        self.assertEqual(self.tarea.proxima_ejecucion, date(2026, 12, 21))

    def test_es_idempotente_el_mismo_dia(self):
        generar_tareas_programadas(self.hoy)
        generar_tareas_programadas(self.hoy)
        self.assertEqual(Ticket.objects.filter(tarea_programada=self.tarea).count(), 1)

    def test_tarea_atrasada_genera_un_solo_ticket_y_salta_al_futuro(self):
        self.tarea.proxima_ejecucion = self.hoy - timedelta(days=20)
        self.tarea.save()

        generar_tareas_programadas(self.hoy)

        self.assertEqual(Ticket.objects.filter(tarea_programada=self.tarea).count(), 1)
        self.tarea.refresh_from_db()
        self.assertGreater(self.tarea.proxima_ejecucion, self.hoy)

    def test_ignora_inactivas_y_futuras(self):
        self.tarea.activa = False
        self.tarea.save()
        TareaProgramada.objects.create(
            titulo='Futura',
            categoria=self.categoria,
            prioridad=self.media,
            frecuencia=F.MENSUAL,
            proxima_ejecucion=self.hoy + timedelta(days=1),
        )
        self.assertEqual(generar_tareas_programadas(self.hoy), [])


class TiempoHabilTests(BaseTicketsTest):
    def test_descuenta_esperas_de_proveedor_y_escalamiento(self):
        inicio = timezone.now() - timedelta(hours=10)
        ticket = self.crear_ticket()
        Ticket.objects.filter(pk=ticket.pk).update(
            fecha_creacion=inicio, fecha_resolucion=inicio + timedelta(hours=10)
        )
        ticket.refresh_from_db()

        # 2h en progreso, 3h esperando proveedor, 1h en progreso, 2h escalado, 2h en progreso.
        tramos = [
            (0, None, Ticket.Estado.NUEVO),
            (0, Ticket.Estado.NUEVO, Ticket.Estado.EN_PROGRESO),
            (2, Ticket.Estado.EN_PROGRESO, Ticket.Estado.ESPERANDO_PROVEEDOR),
            (5, Ticket.Estado.ESPERANDO_PROVEEDOR, Ticket.Estado.EN_PROGRESO),
            (6, Ticket.Estado.EN_PROGRESO, Ticket.Estado.ESCALADO),
            (8, Ticket.Estado.ESCALADO, Ticket.Estado.EN_PROGRESO),
            (10, Ticket.Estado.EN_PROGRESO, Ticket.Estado.RESUELTO),
        ]
        for horas, anterior, nuevo in tramos:
            h = HistorialEstado.objects.create(ticket=ticket, estado_anterior=anterior, estado_nuevo=nuevo)
            HistorialEstado.objects.filter(pk=h.pk).update(fecha_cambio=inicio + timedelta(hours=horas))

        self.assertEqual(tiempo_habil_resolucion(ticket), timedelta(hours=5))


class KpiTests(BaseTicketsTest):
    def test_excluye_actividades_internas(self):
        ahora = timezone.now()
        proyecto = Proyecto.objects.create(nombre='Migracion')
        for tipo, extra in [
            (Ticket.TipoSolicitud.INCIDENCIA, {}),
            (Ticket.TipoSolicitud.REQUERIMIENTO, {}),
            (Ticket.TipoSolicitud.PROYECTO, {'proyecto': proyecto, 'origen': Ticket.Origen.INTERNO}),
            (Ticket.TipoSolicitud.TAREA_PROGRAMADA, {'origen': Ticket.Origen.INTERNO}),
        ]:
            t = self.crear_ticket(tipo_solicitud=tipo, estado=Ticket.Estado.RESUELTO, **extra)
            Ticket.objects.filter(pk=t.pk).update(fecha_resolucion=ahora)

        kpi = calcular_kpis_mes(f'{ahora:%Y-%m}')

        self.assertEqual(kpi['total_resueltos'], 2)
        self.assertEqual(kpi['actividades_internas']['proyecto'], 1)
        self.assertEqual(kpi['actividades_internas']['tarea_programada'], 1)


@mock.patch('tickets.emails._enviar')
class EscalamientoTests(BaseTicketsTest):
    def test_flujo_escalar_y_responder(self, enviar):
        ticket = self.crear_ticket(estado=Ticket.Estado.EN_PROGRESO)
        rrhh = AreaSolicitante.objects.get(nombre='Recursos Humanos')

        esc = escalar_ticket(
            ticket,
            self.agente,
            area=rrhh,
            responsable_nombre='Rita',
            responsable_email='rita@example.com',
            motivo='Aprobar alta de usuario',
        )

        ticket.refresh_from_db()
        self.assertEqual(ticket.estado, Ticket.Estado.ESCALADO)
        self.assertTrue(esc.pendiente)
        enviar.assert_called_once()
        self.assertEqual(enviar.call_args.args[0], 'rita@example.com')

        registrar_respuesta_escalamiento(esc, self.agente, 'Aprobado')

        ticket.refresh_from_db()
        esc.refresh_from_db()
        self.assertEqual(ticket.estado, Ticket.Estado.EN_PROGRESO)
        self.assertFalse(esc.pendiente)
        self.assertEqual(
            list(ticket.historial_estados.values_list('estado_nuevo', flat=True)),
            [Ticket.Estado.ESCALADO, Ticket.Estado.EN_PROGRESO],
        )

    def test_sigue_escalado_si_queda_otro_pendiente(self, enviar):
        ticket = self.crear_ticket(estado=Ticket.Estado.EN_PROGRESO)
        datos = {'responsable_nombre': 'X', 'responsable_email': 'x@example.com', 'motivo': 'm'}
        esc1 = escalar_ticket(ticket, self.agente, area=self.area, **datos)
        escalar_ticket(ticket, self.agente, area=self.area, **datos)

        registrar_respuesta_escalamiento(esc1, self.agente, 'ok')

        ticket.refresh_from_db()
        self.assertEqual(ticket.estado, Ticket.Estado.ESCALADO)


@SIN_MANIFEST
@mock.patch('tickets.emails._enviar')
class PanelTests(BaseTicketsTest):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.usuario)

    def test_bandejas(self, enviar):
        proveedor = Proveedor.objects.create(nombre='ISP')
        proyecto = Proyecto.objects.create(nombre='Migracion')
        incidencia = self.crear_ticket()
        self.crear_ticket(estado=Ticket.Estado.CERRADO)  # cerrada: no aparece en ninguna bandeja
        solicitud = self.crear_ticket(tipo_solicitud=Ticket.TipoSolicitud.REQUERIMIENTO)
        de_proyecto = self.crear_ticket(tipo_solicitud=Ticket.TipoSolicitud.PROYECTO, proyecto=proyecto)
        con_proveedor = self.crear_ticket(proveedor=proveedor)
        programada = self.crear_ticket(tipo_solicitud=Ticket.TipoSolicitud.TAREA_PROGRAMADA)
        escalada = self.crear_ticket(tipo_solicitud=Ticket.TipoSolicitud.REQUERIMIENTO)
        Escalamiento.objects.create(
            ticket=escalada, area=self.area, responsable_nombre='X', responsable_email='x@example.com', motivo='m'
        )

        esperado = {
            'incidencias': {incidencia, con_proveedor},
            'solicitudes': {solicitud, escalada},
            'proyectos': {de_proyecto},
            'proveedores': {con_proveedor},
            'programadas': {programada},
            'escaladas': {escalada},
        }
        for bandeja, tickets in esperado.items():
            with self.subTest(bandeja=bandeja):
                r = self.client.get(reverse('tickets:lista_tickets'), {'bandeja': bandeja})
                self.assertEqual(set(r.context['tickets']), tickets)

    def test_paginas_nuevas_responden(self, enviar):
        proyecto = Proyecto.objects.create(nombre='Migracion')
        Proveedor.objects.create(nombre='ISP')
        for url in [
            reverse('tickets:crear_actividad'),
            reverse('tickets:lista_proyectos'),
            reverse('tickets:detalle_proyecto', args=[proyecto.pk]),
            reverse('tickets:lista_proveedores'),
            reverse('tickets:lista_tareas'),
            reverse('tickets:panel_kpi'),
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_crear_actividad_de_proyecto(self, enviar):
        proyecto = Proyecto.objects.create(nombre='Migracion')
        r = self.client.post(
            reverse('tickets:crear_actividad'),
            {
                'tipo_solicitud': Ticket.TipoSolicitud.PROYECTO,
                'titulo': 'Configurar servidor',
                'descripcion': 'Instalar y configurar',
                'categoria': self.categoria.pk,
                'area_solicitante': self.area.pk,
                'prioridad': self.media.pk,
                'agente_asignado': self.agente.pk,
                'proyecto': proyecto.pk,
            },
        )
        ticket = Ticket.objects.get(titulo='Configurar servidor')
        self.assertRedirects(r, reverse('tickets:detalle_ticket', args=[ticket.codigo]))
        self.assertEqual(ticket.origen, Ticket.Origen.INTERNO)
        self.assertEqual(ticket.estado, Ticket.Estado.ASIGNADO)
        self.assertEqual(proyecto.avance, 0)

    def test_actividad_de_proyecto_exige_proyecto(self, enviar):
        r = self.client.post(
            reverse('tickets:crear_actividad'),
            {
                'tipo_solicitud': Ticket.TipoSolicitud.PROYECTO,
                'titulo': 'x',
                'descripcion': 'x',
                'categoria': self.categoria.pk,
                'area_solicitante': self.area.pk,
                'prioridad': self.media.pk,
            },
        )
        self.assertEqual(r.status_code, 200)
        self.assertIn('proyecto', r.context['form'].errors)

    def test_detalle_nota_y_escalar(self, enviar):
        ticket = self.crear_ticket()
        url = reverse('tickets:detalle_ticket', args=[ticket.codigo])

        self.client.post(url, {'accion': 'nota', 'texto': 'Llame al proveedor'})
        self.assertEqual(ticket.notas.get().texto, 'Llame al proveedor')

        self.client.post(
            url,
            {
                'accion': 'escalar',
                'area': self.area.pk,
                'responsable_nombre': 'Rita',
                'responsable_email': 'rita@example.com',
                'motivo': 'Necesitamos aprobacion',
            },
        )
        ticket.refresh_from_db()
        self.assertEqual(ticket.estado, Ticket.Estado.ESCALADO)

        esc = ticket.escalamientos.get()
        self.client.post(url, {'accion': 'responder', 'escalamiento_id': esc.pk, 'respuesta': 'Listo'})
        ticket.refresh_from_db()
        self.assertEqual(ticket.estado, Ticket.Estado.EN_PROGRESO)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_cerrar_actividad_interna_no_envia_correo_ni_encuesta(self, enviar):
        ticket = self.crear_ticket(
            tipo_solicitud=Ticket.TipoSolicitud.TAREA_PROGRAMADA,
            origen=Ticket.Origen.INTERNO,
            estado=Ticket.Estado.EN_PROGRESO,
        )
        self.client.post(
            reverse('tickets:detalle_ticket', args=[ticket.codigo]),
            {'accion': 'gestion', 'estado': Ticket.Estado.CERRADO},
        )
        ticket.refresh_from_db()
        self.assertEqual(ticket.estado, Ticket.Estado.CERRADO)
        self.assertFalse(hasattr(ticket, 'encuesta_csat'))
        enviar.assert_not_called()


class FormularioPublicoTests(BaseTicketsTest):
    def datos(self, **kwargs):
        d = {
            'tipo_solicitud': Ticket.TipoSolicitud.INCIDENCIA,
            'categoria': self.categoria.pk,
            'area_solicitante': self.area.pk,
            'titulo': 't',
            'descripcion': 'd',
            'solicitante_nombre': 'Ana',
            'solicitante_email': 'ana@example.com',
        }
        d.update(kwargs)
        return d

    def test_rechaza_tipos_internos(self):
        form = TicketPublicoForm(self.datos(tipo_solicitud=Ticket.TipoSolicitud.PROYECTO))
        self.assertIn('tipo_solicitud', form.errors)

    def test_exige_datos_del_solicitante(self):
        form = TicketPublicoForm(self.datos(solicitante_nombre='', solicitante_email=''))
        self.assertIn('solicitante_nombre', form.errors)
        self.assertIn('solicitante_email', form.errors)
