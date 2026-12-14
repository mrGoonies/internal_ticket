from django.contrib import admin

from .models import (
    Adjunto,
    Agente,
    AreaSolicitante,
    ArticuloKB,
    Categoria,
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


class HistorialEstadoInline(admin.TabularInline):
    model = HistorialEstado
    extra = 0
    readonly_fields = ['estado_anterior', 'estado_nuevo', 'agente', 'comentario', 'fecha_cambio']
    can_delete = False
    ordering = ['fecha_cambio']


class NotaTicketInline(admin.TabularInline):
    model = NotaTicket
    extra = 0
    readonly_fields = ['fecha']


class EscalamientoInline(admin.StackedInline):
    model = Escalamiento
    extra = 0
    readonly_fields = ['fecha_escalamiento']


class AdjuntoInline(admin.TabularInline):
    model = Adjunto
    extra = 0
    readonly_fields = ['subido_at']


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = [
        'codigo',
        'titulo',
        'tipo_solicitud',
        'estado',
        'prioridad',
        'area_solicitante',
        'agente_asignado',
        'fecha_creacion',
    ]
    list_filter = [
        'tipo_solicitud',
        'origen',
        'estado',
        'prioridad',
        'categoria',
        'area_solicitante',
        'proyecto',
        'proveedor',
    ]
    search_fields = [
        'codigo',
        'titulo',
        'descripcion',
        'solicitante_nombre',
        'solicitante_email',
        'caso_proveedor',
    ]
    readonly_fields = ['codigo', 'fecha_creacion']
    inlines = [HistorialEstadoInline, NotaTicketInline, EscalamientoInline, AdjuntoInline]


@admin.register(Agente)
class AgenteAdmin(admin.ModelAdmin):
    list_display = ['usuario', 'rol', 'activo']
    list_filter = ['rol', 'activo']


@admin.register(Prioridad)
class PrioridadAdmin(admin.ModelAdmin):
    list_display = ['nombre', 'orden', 'sla_primera_respuesta_horas', 'sla_resolucion_horas']
    ordering = ['orden']


@admin.register(Categoria)
class CategoriaAdmin(admin.ModelAdmin):
    list_display = ['nombre']


@admin.register(AreaSolicitante)
class AreaSolicitanteAdmin(admin.ModelAdmin):
    list_display = ['nombre']


@admin.register(EncuestaCSAT)
class EncuestaCSATAdmin(admin.ModelAdmin):
    list_display = ['ticket', 'calificacion', 'enviado_at', 'respondido_at']
    list_filter = ['calificacion']
    readonly_fields = ['token']


@admin.register(ArticuloKB)
class ArticuloKBAdmin(admin.ModelAdmin):
    list_display = ['titulo', 'categoria', 'creado_por', 'actualizado_at']
    list_filter = ['categoria']
    search_fields = ['titulo', 'sintoma', 'solucion', 'tags']


@admin.register(HistorialEstado)
class HistorialEstadoAdmin(admin.ModelAdmin):
    list_display = ['ticket', 'estado_anterior', 'estado_nuevo', 'agente', 'fecha_cambio']
    list_filter = ['estado_nuevo']


@admin.register(Proyecto)
class ProyectoAdmin(admin.ModelAdmin):
    list_display = ['nombre', 'estado', 'responsable', 'fecha_inicio', 'fecha_fin_estimada']
    list_filter = ['estado']
    search_fields = ['nombre', 'descripcion']


@admin.register(Proveedor)
class ProveedorAdmin(admin.ModelAdmin):
    list_display = ['nombre', 'servicio', 'contacto_nombre', 'contacto_email', 'telefono', 'activo']
    list_filter = ['activo']
    search_fields = ['nombre', 'servicio', 'contacto_nombre']


@admin.register(TareaProgramada)
class TareaProgramadaAdmin(admin.ModelAdmin):
    list_display = ['titulo', 'frecuencia', 'proxima_ejecucion', 'agente_asignado', 'activa']
    list_filter = ['frecuencia', 'activa']
    search_fields = ['titulo', 'descripcion']


@admin.register(Escalamiento)
class EscalamientoAdmin(admin.ModelAdmin):
    list_display = ['ticket', 'area', 'responsable_nombre', 'fecha_escalamiento', 'fecha_compromiso', 'fecha_respuesta']
    list_filter = ['area']
    search_fields = ['ticket__codigo', 'responsable_nombre', 'motivo']
