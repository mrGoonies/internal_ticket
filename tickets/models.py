import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class Agente(models.Model):
    class Rol(models.TextChoices):
        L1 = 'L1', 'Soporte L1'
        L2 = 'L2', 'Soporte L2'
        GERENCIA = 'GERENCIA', 'Gerencia (solo lectura)'

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='agente'
    )
    rol = models.CharField(max_length=10, choices=Rol.choices, default=Rol.L1)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return f'{self.usuario.get_full_name() or self.usuario.username} ({self.get_rol_display()})'


class Prioridad(models.Model):
    nombre = models.CharField(max_length=20, unique=True)
    orden = models.PositiveSmallIntegerField(
        help_text='Menor numero = mayor prioridad. Se usa para ordenar listados.'
    )
    sla_primera_respuesta_horas = models.PositiveIntegerField()
    sla_resolucion_horas = models.PositiveIntegerField()

    class Meta:
        ordering = ['orden']
        verbose_name = 'Prioridad'
        verbose_name_plural = 'Prioridades'

    def __str__(self):
        return self.nombre


class Categoria(models.Model):
    nombre = models.CharField(max_length=60, unique=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'Categoria'
        verbose_name_plural = 'Categorias'

    def __str__(self):
        return self.nombre


class AreaSolicitante(models.Model):
    nombre = models.CharField(max_length=60, unique=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'Area solicitante'
        verbose_name_plural = 'Areas solicitantes'

    def __str__(self):
        return self.nombre


class Proveedor(models.Model):
    nombre = models.CharField(max_length=120, unique=True)
    servicio = models.CharField(
        max_length=150, blank=True, help_text='Que provee: internet, licencias, soporte de impresoras...'
    )
    contacto_nombre = models.CharField(max_length=120, blank=True)
    contacto_email = models.EmailField(blank=True)
    telefono = models.CharField(max_length=40, blank=True)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'Proveedor'
        verbose_name_plural = 'Proveedores'

    def __str__(self):
        return self.nombre


class Proyecto(models.Model):
    class Estado(models.TextChoices):
        ACTIVO = 'ACTIVO', 'Activo'
        PAUSADO = 'PAUSADO', 'Pausado'
        CERRADO = 'CERRADO', 'Cerrado'

    nombre = models.CharField(max_length=150)
    descripcion = models.TextField(blank=True)
    responsable = models.ForeignKey(
        Agente, on_delete=models.SET_NULL, null=True, blank=True, related_name='proyectos'
    )
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.ACTIVO)
    fecha_inicio = models.DateField(default=timezone.localdate)
    fecha_fin_estimada = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['estado', '-fecha_inicio']
        verbose_name = 'Proyecto'
        verbose_name_plural = 'Proyectos'

    def __str__(self):
        return self.nombre

    @property
    def avance(self):
        """Porcentaje de actividades resueltas o cerradas (None si no tiene actividades)."""
        total = self.actividades.count()
        if not total:
            return None
        hechas = self.actividades.filter(estado__in=Ticket.ESTADOS_FINALES).count()
        return round(hechas / total * 100)


class TareaProgramada(models.Model):
    class Frecuencia(models.TextChoices):
        DIARIA = 'DIARIA', 'Diaria'
        SEMANAL = 'SEMANAL', 'Semanal'
        MENSUAL = 'MENSUAL', 'Mensual'
        TRIMESTRAL = 'TRIMESTRAL', 'Trimestral'
        ANUAL = 'ANUAL', 'Anual'

    titulo = models.CharField(max_length=150)
    descripcion = models.TextField(blank=True)
    categoria = models.ForeignKey(Categoria, on_delete=models.PROTECT, related_name='tareas_programadas')
    prioridad = models.ForeignKey(Prioridad, on_delete=models.PROTECT, related_name='tareas_programadas')
    agente_asignado = models.ForeignKey(
        Agente, on_delete=models.SET_NULL, null=True, blank=True, related_name='tareas_programadas'
    )
    frecuencia = models.CharField(max_length=10, choices=Frecuencia.choices)
    proxima_ejecucion = models.DateField(
        help_text='Fecha en que se generara el proximo ticket. Se avanza sola despues de cada ejecucion.'
    )
    dias_para_completar = models.PositiveSmallIntegerField(
        default=1, help_text='Plazo (en dias) que se fija como fecha compromiso del ticket generado.'
    )
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ['proxima_ejecucion']
        verbose_name = 'Tarea programada'
        verbose_name_plural = 'Tareas programadas'

    def __str__(self):
        return f'{self.titulo} ({self.get_frecuencia_display()})'


class Ticket(models.Model):
    class TipoSolicitud(models.TextChoices):
        INCIDENCIA = 'INCIDENCIA', 'Incidencia'
        REQUERIMIENTO = 'REQUERIMIENTO', 'Requerimiento'
        PROYECTO = 'PROYECTO', 'Actividad de proyecto'
        TAREA_PROGRAMADA = 'TAREA_PROGRAMADA', 'Tarea programada'

    class Estado(models.TextChoices):
        NUEVO = 'NUEVO', 'Nuevo'
        ASIGNADO = 'ASIGNADO', 'Asignado'
        EN_PROGRESO = 'EN_PROGRESO', 'En progreso'
        ESPERANDO_USUARIO = 'ESPERANDO_USUARIO', 'Esperando al usuario'
        ESPERANDO_PROVEEDOR = 'ESPERANDO_PROVEEDOR', 'Esperando proveedor'
        ESCALADO = 'ESCALADO', 'Escalado a otra area'
        RESUELTO = 'RESUELTO', 'Resuelto'
        CERRADO = 'CERRADO', 'Cerrado'

    class Origen(models.TextChoices):
        FORMULARIO = 'FORMULARIO', 'Formulario web'
        INTERNO = 'INTERNO', 'Creado por TI'

    # Tipos que vienen de usuarios y cuentan para el KPI con bono; el resto
    # son actividades internas del equipo de TI.
    TIPOS_USUARIO = (TipoSolicitud.INCIDENCIA, TipoSolicitud.REQUERIMIENTO)
    ESTADOS_FINALES = (Estado.RESUELTO, Estado.CERRADO)

    codigo = models.CharField(max_length=12, unique=True, blank=True)

    tipo_solicitud = models.CharField(max_length=20, choices=TipoSolicitud.choices)
    origen = models.CharField(max_length=12, choices=Origen.choices, default=Origen.FORMULARIO)
    titulo = models.CharField(max_length=150)
    descripcion = models.TextField()

    categoria = models.ForeignKey(
        Categoria, on_delete=models.PROTECT, related_name='tickets'
    )
    area_solicitante = models.ForeignKey(
        AreaSolicitante, on_delete=models.PROTECT, related_name='tickets'
    )
    prioridad = models.ForeignKey(
        Prioridad, on_delete=models.PROTECT, related_name='tickets'
    )

    solicitante_nombre = models.CharField(max_length=120, blank=True)
    solicitante_email = models.EmailField(blank=True)

    estado = models.CharField(
        max_length=20, choices=Estado.choices, default=Estado.NUEVO, db_index=True
    )
    agente_asignado = models.ForeignKey(
        Agente,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='tickets_asignados',
    )

    fecha_creacion = models.DateTimeField(auto_now_add=True, db_index=True)
    fecha_primera_respuesta = models.DateTimeField(null=True, blank=True)
    fecha_resolucion = models.DateTimeField(null=True, blank=True)
    fecha_cierre = models.DateTimeField(null=True, blank=True)

    solucion_aplicada = models.TextField(blank=True)

    proyecto = models.ForeignKey(
        Proyecto, on_delete=models.SET_NULL, null=True, blank=True, related_name='actividades'
    )
    proveedor = models.ForeignKey(
        Proveedor, on_delete=models.SET_NULL, null=True, blank=True, related_name='casos'
    )
    caso_proveedor = models.CharField(
        max_length=60, blank=True, help_text='Numero de caso o ticket que entrega el proveedor.'
    )
    fecha_compromiso = models.DateField(null=True, blank=True)
    tarea_programada = models.ForeignKey(
        TareaProgramada, on_delete=models.SET_NULL, null=True, blank=True, related_name='tickets_generados'
    )

    class Meta:
        ordering = ['-fecha_creacion']

    def __str__(self):
        return f'{self.codigo} - {self.titulo}'

    @property
    def es_interno(self):
        return self.origen == self.Origen.INTERNO or self.tipo_solicitud not in self.TIPOS_USUARIO

    @property
    def vencido(self):
        """Abierto y pasado de su fecha compromiso o, si no tiene, de su SLA de resolucion."""
        if self.estado in self.ESTADOS_FINALES:
            return False
        if self.fecha_compromiso:
            return timezone.localdate() > self.fecha_compromiso
        limite = self.fecha_creacion + timedelta(hours=self.prioridad.sla_resolucion_horas)
        return timezone.now() > limite

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        super().save(*args, **kwargs)
        if is_new and not self.codigo:
            self.codigo = f'TCK-{self.pk:06d}'
            super().save(update_fields=['codigo'])


class HistorialEstado(models.Model):
    ticket = models.ForeignKey(
        Ticket, on_delete=models.CASCADE, related_name='historial_estados'
    )
    estado_anterior = models.CharField(
        max_length=20, choices=Ticket.Estado.choices, null=True, blank=True
    )
    estado_nuevo = models.CharField(max_length=20, choices=Ticket.Estado.choices)
    agente = models.ForeignKey(
        Agente, on_delete=models.SET_NULL, null=True, blank=True
    )
    comentario = models.TextField(blank=True)
    fecha_cambio = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['fecha_cambio']
        verbose_name = 'Historial de estado'
        verbose_name_plural = 'Historial de estados'

    def __str__(self):
        return f'{self.ticket.codigo}: {self.estado_anterior} -> {self.estado_nuevo}'


class EncuestaCSAT(models.Model):
    class Calificacion(models.IntegerChoices):
        UNA_ESTRELLA = 1, '1 estrella'
        DOS_ESTRELLAS = 2, '2 estrellas'
        TRES_ESTRELLAS = 3, '3 estrellas'
        CUATRO_ESTRELLAS = 4, '4 estrellas'
        CINCO_ESTRELLAS = 5, '5 estrellas'

    ticket = models.OneToOneField(
        Ticket, on_delete=models.CASCADE, related_name='encuesta_csat'
    )
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    calificacion = models.PositiveSmallIntegerField(
        choices=Calificacion.choices, null=True, blank=True
    )
    comentario = models.TextField(blank=True)
    enviado_at = models.DateTimeField(null=True, blank=True)
    respondido_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Encuesta CSAT'
        verbose_name_plural = 'Encuestas CSAT'

    def __str__(self):
        return f'Encuesta {self.ticket.codigo} - {self.calificacion or "sin responder"}'


class ArticuloKB(models.Model):
    titulo = models.CharField(max_length=150)
    categoria = models.ForeignKey(
        Categoria, on_delete=models.PROTECT, related_name='articulos_kb'
    )
    sintoma = models.TextField(help_text='Como se manifiesta el problema')
    solucion = models.TextField()
    tags = models.CharField(
        max_length=255, blank=True, help_text='Palabras clave separadas por coma'
    )
    ticket_origen = models.ForeignKey(
        Ticket,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='articulos_generados',
    )
    creado_por = models.ForeignKey(Agente, on_delete=models.SET_NULL, null=True)
    creado_at = models.DateTimeField(auto_now_add=True)
    actualizado_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-actualizado_at']
        verbose_name = 'Articulo de base de conocimiento'
        verbose_name_plural = 'Articulos de base de conocimiento'

    def __str__(self):
        return self.titulo


class NotaTicket(models.Model):
    """Bitacora de seguimiento que no implica cambio de estado."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name='notas')
    agente = models.ForeignKey(Agente, on_delete=models.SET_NULL, null=True, blank=True)
    texto = models.TextField()
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['fecha']
        verbose_name = 'Nota de seguimiento'
        verbose_name_plural = 'Notas de seguimiento'

    def __str__(self):
        return f'{self.ticket.codigo} - nota {self.fecha:%d-%m-%Y}'


class Escalamiento(models.Model):
    """Derivacion de un ticket a otro departamento, con seguimiento hasta su respuesta."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name='escalamientos')
    area = models.ForeignKey(AreaSolicitante, on_delete=models.PROTECT, related_name='escalamientos')
    responsable_nombre = models.CharField(max_length=120)
    responsable_email = models.EmailField()
    motivo = models.TextField()
    fecha_compromiso = models.DateField(null=True, blank=True)
    escalado_por = models.ForeignKey(
        Agente, on_delete=models.SET_NULL, null=True, blank=True, related_name='escalamientos_hechos'
    )
    fecha_escalamiento = models.DateTimeField(auto_now_add=True)
    respuesta = models.TextField(blank=True)
    fecha_respuesta = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-fecha_escalamiento']
        verbose_name = 'Escalamiento'
        verbose_name_plural = 'Escalamientos'

    def __str__(self):
        return f'{self.ticket.codigo} -> {self.area}'

    @property
    def pendiente(self):
        return self.fecha_respuesta is None


class Adjunto(models.Model):
    ticket = models.ForeignKey(
        Ticket, on_delete=models.CASCADE, related_name='adjuntos'
    )
    archivo = models.FileField(upload_to='adjuntos/%Y/%m/')
    subido_por = models.ForeignKey(
        Agente, on_delete=models.SET_NULL, null=True, blank=True
    )
    subido_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.ticket.codigo} - {self.archivo.name}'
