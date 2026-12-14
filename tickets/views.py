from functools import wraps

from django.contrib.auth.decorators import login_required
from django.db import models
from django.db.models import Count, Max, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from xhtml2pdf import pisa

from . import emails
from .forms import (
    EncuestaCSATForm,
    EscalamientoForm,
    NotaTicketForm,
    RespuestaEscalamientoForm,
    TicketGestionForm,
    TicketInternoForm,
    TicketPublicoForm,
)
from .models import (
    Adjunto,
    EncuestaCSAT,
    Escalamiento,
    HistorialEstado,
    NotaTicket,
    Prioridad,
    Proveedor,
    Proyecto,
    TareaProgramada,
    Ticket,
)
from .services import (
    calcular_kpis_mes,
    escalar_ticket,
    inferir_prioridad,
    registrar_respuesta_escalamiento,
)

SESSION_KEY_ULTIMO_TICKET = 'ultimo_ticket_id'

# Grupos mutuamente excluyentes (cubren todos los estados sin superposicion),
# para poder mostrarlos como una barra de distribucion proporcional.
GRUPOS_ESTADO = {
    'abiertos': [Ticket.Estado.NUEVO],
    'proceso': [
        Ticket.Estado.ASIGNADO,
        Ticket.Estado.EN_PROGRESO,
        Ticket.Estado.ESPERANDO_USUARIO,
    ],
    'cerrados': [Ticket.Estado.RESUELTO, Ticket.Estado.CERRADO],
}
GRUPOS_ESTADO['proceso'] += [Ticket.Estado.ESPERANDO_PROVEEDOR, Ticket.Estado.ESCALADO]

# Una bandeja por cada frente de trabajo del equipo de soporte. Todas muestran
# solo lo abierto (no resuelto ni cerrado): son listas de trabajo pendiente.
BANDEJAS = {
    'incidencias': ('Incidencias pendientes', Q(tipo_solicitud=Ticket.TipoSolicitud.INCIDENCIA)),
    'solicitudes': ('Solicitudes de usuarios', Q(tipo_solicitud=Ticket.TipoSolicitud.REQUERIMIENTO)),
    'proyectos': ('Proyectos', Q(tipo_solicitud=Ticket.TipoSolicitud.PROYECTO)),
    'proveedores': (
        'Proveedores',
        Q(proveedor__isnull=False) | Q(estado=Ticket.Estado.ESPERANDO_PROVEEDOR),
    ),
    'programadas': ('Tareas programadas', Q(tipo_solicitud=Ticket.TipoSolicitud.TAREA_PROGRAMADA)),
    'escaladas': (
        'Escaladas a otras areas',
        Q(estado=Ticket.Estado.ESCALADO)
        | Q(pk__in=Escalamiento.objects.filter(fecha_respuesta__isnull=True).values('ticket_id')),
    ),
}


def agente_requerido(vista):
    """login_required + exige perfil de Agente; lo entrega como argumento 'agente'."""

    @login_required
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        agente = getattr(request.user, 'agente', None)
        if agente is None:
            return render(request, 'tickets/sin_perfil_agente.html')
        return vista(request, agente, *args, **kwargs)

    return envoltura


def crear_ticket(request):
    if request.method == 'POST':
        form = TicketPublicoForm(request.POST, request.FILES)
        if form.is_valid():
            ticket = form.save(commit=False)
            ticket.prioridad = inferir_prioridad(ticket.tipo_solicitud, ticket.categoria)
            ticket.save()

            HistorialEstado.objects.create(
                ticket=ticket,
                estado_anterior=None,
                estado_nuevo=Ticket.Estado.NUEVO,
                comentario='Ticket creado por el solicitante via formulario web.',
            )

            for archivo in request.FILES.getlist('adjuntos'):
                Adjunto.objects.create(ticket=ticket, archivo=archivo)

            emails.notificar_ticket_creado(ticket)

            # Se guarda en la sesion (no en la URL) para que el codigo del ticket,
            # que es correlativo y adivinable, no sirva para ver tickets ajenos.
            request.session[SESSION_KEY_ULTIMO_TICKET] = ticket.pk
            return redirect('tickets:ticket_creado')
    else:
        form = TicketPublicoForm()

    return render(request, 'tickets/crear_ticket.html', {'form': form})


def ticket_creado(request):
    ticket_id = request.session.get(SESSION_KEY_ULTIMO_TICKET)
    if not ticket_id:
        return redirect('tickets:crear_ticket')
    ticket = get_object_or_404(Ticket, pk=ticket_id)
    return render(request, 'tickets/ticket_creado.html', {'ticket': ticket})


@agente_requerido
def lista_tickets(request, agente):
    tickets = Ticket.objects.select_related(
        'categoria', 'area_solicitante', 'prioridad', 'agente_asignado__usuario'
    )

    abiertos = Ticket.objects.exclude(estado__in=Ticket.ESTADOS_FINALES)
    bandejas = [
        {'clave': clave, 'nombre': nombre, 'total': abiertos.filter(filtro).count()}
        for clave, (nombre, filtro) in BANDEJAS.items()
    ]
    bandeja = request.GET.get('bandeja')
    if bandeja in BANDEJAS:
        tickets = tickets.exclude(estado__in=Ticket.ESTADOS_FINALES).filter(BANDEJAS[bandeja][1])
    else:
        bandeja = ''

    estado = request.GET.get('estado')
    vista = request.GET.get('vista')
    tipo_solicitud = request.GET.get('tipo_solicitud')
    prioridad = request.GET.get('prioridad')
    q = request.GET.get('q')

    if tipo_solicitud:
        tickets = tickets.filter(tipo_solicitud=tipo_solicitud)
    if prioridad:
        tickets = tickets.filter(prioridad_id=prioridad)
    if q:
        tickets = tickets.filter(models.Q(codigo__icontains=q) | models.Q(titulo__icontains=q))

    conteos = {
        'todos': tickets.count(),
        'abiertos': tickets.filter(estado__in=GRUPOS_ESTADO['abiertos']).count(),
        'proceso': tickets.filter(estado__in=GRUPOS_ESTADO['proceso']).count(),
        'cerrados': tickets.filter(estado__in=GRUPOS_ESTADO['cerrados']).count(),
    }

    if estado:
        tickets = tickets.filter(estado=estado)
    elif vista in GRUPOS_ESTADO:
        tickets = tickets.filter(estado__in=GRUPOS_ESTADO[vista])

    return render(
        request,
        'tickets/lista_tickets.html',
        {
            'agente': agente,
            'tickets': tickets,
            'estados': Ticket.Estado.choices,
            'tipos': Ticket.TipoSolicitud.choices,
            'prioridades': Prioridad.objects.order_by('orden'),
            'conteos': conteos,
            'bandejas': bandejas,
            'filtros': {
                'bandeja': bandeja,
                'estado': estado or '',
                'vista': vista or '',
                'tipo_solicitud': tipo_solicitud or '',
                'prioridad': prioridad or '',
                'q': q or '',
            },
        },
    )


@agente_requerido
def detalle_ticket(request, agente, codigo):
    ticket = get_object_or_404(
        Ticket.objects.select_related('prioridad', 'categoria', 'area_solicitante', 'proyecto', 'proveedor'),
        codigo=codigo,
    )

    form = TicketGestionForm(instance=ticket)
    nota_form = NotaTicketForm()
    escalar_form = EscalamientoForm()
    respuesta_form = RespuestaEscalamientoForm()

    if request.method == 'POST':
        accion = request.POST.get('accion', 'gestion')

        if accion == 'nota':
            nota_form = NotaTicketForm(request.POST)
            if nota_form.is_valid():
                NotaTicket.objects.create(ticket=ticket, agente=agente, texto=nota_form.cleaned_data['texto'])
                return redirect('tickets:detalle_ticket', codigo=ticket.codigo)

        elif accion == 'escalar':
            escalar_form = EscalamientoForm(request.POST)
            if escalar_form.is_valid():
                escalar_ticket(ticket, agente, **escalar_form.cleaned_data)
                return redirect('tickets:detalle_ticket', codigo=ticket.codigo)

        elif accion == 'responder':
            respuesta_form = RespuestaEscalamientoForm(request.POST)
            if respuesta_form.is_valid():
                escalamiento = get_object_or_404(
                    ticket.escalamientos,
                    pk=respuesta_form.cleaned_data['escalamiento_id'],
                    fecha_respuesta__isnull=True,
                )
                registrar_respuesta_escalamiento(escalamiento, agente, respuesta_form.cleaned_data['respuesta'])
                return redirect('tickets:detalle_ticket', codigo=ticket.codigo)

        else:
            # Instancia aparte: si el form es invalido, is_valid() igual escribe
            # los datos sobre su instancia y el encabezado mostraria valores no guardados.
            guardado, form = _guardar_gestion(request, Ticket.objects.get(pk=ticket.pk), agente)
            if guardado:
                return redirect('tickets:detalle_ticket', codigo=ticket.codigo)

    return render(
        request,
        'tickets/detalle_ticket.html',
        {
            'agente': agente,
            'ticket': ticket,
            'form': form,
            'nota_form': nota_form,
            'escalar_form': escalar_form,
            'respuesta_form': respuesta_form,
            'historial': ticket.historial_estados.select_related('agente__usuario'),
            'notas': ticket.notas.select_related('agente__usuario'),
            'escalamientos': ticket.escalamientos.select_related('area', 'escalado_por__usuario'),
            'adjuntos': ticket.adjuntos.all(),
        },
    )


def _guardar_gestion(request, ticket, agente):
    """Aplica el formulario de gestion (estado, asignacion, etc.). Devuelve (guardado, form)."""
    # Se captura antes de instanciar el form: ModelForm.is_valid() ya
    # escribe los datos limpios sobre esta misma instancia (_post_clean),
    # asi que leer ticket.estado despues del is_valid() daria el nuevo
    # valor, no el anterior.
    estado_anterior = ticket.estado
    form = TicketGestionForm(request.POST, instance=ticket)
    if not form.is_valid():
        return False, form

    ticket = form.save(commit=False)
    estado_nuevo = ticket.estado
    ahora = timezone.now()
    encuesta = None

    if estado_nuevo != estado_anterior:
        HistorialEstado.objects.create(
            ticket=ticket,
            estado_anterior=estado_anterior,
            estado_nuevo=estado_nuevo,
            agente=agente,
            comentario=form.cleaned_data.get('comentario', ''),
        )
        if estado_anterior == Ticket.Estado.NUEVO and ticket.fecha_primera_respuesta is None:
            ticket.fecha_primera_respuesta = ahora
        if estado_nuevo == Ticket.Estado.RESUELTO and ticket.fecha_resolucion is None:
            ticket.fecha_resolucion = ahora
        if estado_nuevo == Ticket.Estado.CERRADO:
            if ticket.fecha_cierre is None:
                ticket.fecha_cierre = ahora
            # La encuesta CSAT es para usuarios; las actividades internas no la llevan.
            if not ticket.es_interno:
                encuesta, _ = EncuestaCSAT.objects.get_or_create(ticket=ticket)

    ticket.save()

    if estado_nuevo != estado_anterior:
        emails.notificar_cambio_estado(ticket)
        if encuesta is not None:
            encuesta.enviado_at = ahora
            encuesta.save(update_fields=['enviado_at'])
            emails.notificar_encuesta_csat(encuesta)
    return True, form


@agente_requerido
def crear_actividad(request, agente):
    if request.method == 'POST':
        form = TicketInternoForm(request.POST)
        if form.is_valid():
            ticket = form.save(commit=False)
            ticket.origen = Ticket.Origen.INTERNO
            ticket.solicitante_nombre = request.user.get_full_name() or request.user.username
            ticket.solicitante_email = request.user.email
            if ticket.agente_asignado:
                ticket.estado = Ticket.Estado.ASIGNADO
            ticket.save()
            HistorialEstado.objects.create(
                ticket=ticket,
                estado_anterior=None,
                estado_nuevo=ticket.estado,
                agente=agente,
                comentario='Actividad creada por TI desde el panel.',
            )
            return redirect('tickets:detalle_ticket', codigo=ticket.codigo)
    else:
        inicial = {'tipo_solicitud': request.GET.get('tipo'), 'agente_asignado': agente}
        if request.GET.get('proyecto'):
            inicial['proyecto'] = request.GET['proyecto']
        if request.GET.get('proveedor'):
            inicial['proveedor'] = request.GET['proveedor']
        form = TicketInternoForm(initial=inicial)

    return render(request, 'tickets/crear_actividad.html', {'agente': agente, 'form': form})


@agente_requerido
def lista_proyectos(request, agente):
    proyectos = Proyecto.objects.select_related('responsable__usuario').annotate(
        total=Count('actividades'),
        hechas=Count('actividades', filter=Q(actividades__estado__in=Ticket.ESTADOS_FINALES)),
    )
    for p in proyectos:
        p.pct = round(p.hechas / p.total * 100) if p.total else 0
    return render(request, 'tickets/lista_proyectos.html', {'agente': agente, 'proyectos': proyectos})


@agente_requerido
def detalle_proyecto(request, agente, pk):
    proyecto = get_object_or_404(Proyecto.objects.select_related('responsable__usuario'), pk=pk)
    actividades = proyecto.actividades.select_related('prioridad', 'agente_asignado__usuario').order_by(
        'fecha_compromiso', 'fecha_creacion'
    )
    return render(
        request,
        'tickets/detalle_proyecto.html',
        {'agente': agente, 'proyecto': proyecto, 'actividades': actividades},
    )


@agente_requerido
def lista_proveedores(request, agente):
    proveedores = Proveedor.objects.filter(activo=True).prefetch_related(
        models.Prefetch(
            'casos',
            queryset=Ticket.objects.exclude(estado__in=Ticket.ESTADOS_FINALES)
            .select_related('prioridad', 'agente_asignado__usuario')
            .order_by('fecha_compromiso', 'fecha_creacion'),
            to_attr='casos_abiertos',
        )
    )
    return render(request, 'tickets/lista_proveedores.html', {'agente': agente, 'proveedores': proveedores})


@agente_requerido
def lista_tareas(request, agente):
    tareas = TareaProgramada.objects.select_related(
        'categoria', 'prioridad', 'agente_asignado__usuario'
    ).annotate(ultima_generacion=Max('tickets_generados__fecha_creacion'))
    return render(request, 'tickets/lista_tareas.html', {'agente': agente, 'tareas': tareas})


def responder_encuesta(request, token):
    encuesta = get_object_or_404(EncuestaCSAT, token=token)

    if encuesta.respondido_at:
        return render(request, 'tickets/encuesta_gracias.html', {'encuesta': encuesta})

    if request.method == 'POST':
        form = EncuestaCSATForm(request.POST, instance=encuesta)
        if form.is_valid():
            encuesta = form.save(commit=False)
            encuesta.respondido_at = timezone.now()
            encuesta.save()
            return redirect('tickets:responder_encuesta', token=token)
    else:
        form = EncuestaCSATForm(instance=encuesta)

    return render(
        request,
        'tickets/encuesta.html',
        {'form': form, 'encuesta': encuesta},
    )


@agente_requerido
def panel_kpi(request, agente):
    contexto = calcular_kpis_mes(request.GET.get('mes'))
    contexto['agente'] = agente
    return render(request, 'tickets/panel_kpi.html', contexto)


@agente_requerido
def panel_kpi_pdf(request, agente):
    contexto = calcular_kpis_mes(request.GET.get('mes'))
    contexto['agente'] = agente
    contexto['generado_at'] = timezone.now()

    html = render_to_string('tickets/panel_kpi_pdf.html', contexto)
    response = HttpResponse(content_type='application/pdf')
    nombre_archivo = f"kpi-{contexto['anio']}-{contexto['mes']:02d}.pdf"
    response['Content-Disposition'] = f'attachment; filename="{nombre_archivo}"'

    pisa.CreatePDF(html, dest=response, encoding='utf-8')
    return response
