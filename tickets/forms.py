from django import forms

from .models import (
    Agente,
    AreaSolicitante,
    Categoria,
    EncuestaCSAT,
    Escalamiento,
    NotaTicket,
    Proveedor,
    Proyecto,
    Ticket,
)

FECHA = forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')


class MultiFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class TicketPublicoForm(forms.ModelForm):
    adjuntos = forms.FileField(
        widget=MultiFileInput(attrs={'multiple': True}),
        required=False,
        label='Adjuntos',
    )

    class Meta:
        model = Ticket
        fields = [
            'tipo_solicitud',
            'categoria',
            'area_solicitante',
            'titulo',
            'descripcion',
            'solicitante_nombre',
            'solicitante_email',
        ]
        widgets = {
            'tipo_solicitud': forms.RadioSelect,
            'titulo': forms.TextInput(
                attrs={'placeholder': 'Ej: No puedo acceder al correo corporativo'}
            ),
            'descripcion': forms.Textarea(
                attrs={
                    'rows': 5,
                    'placeholder': 'Cuenta que pasa, desde cuando y que has intentado.',
                }
            ),
            'solicitante_nombre': forms.TextInput(attrs={'placeholder': 'Nombre y apellido'}),
            'solicitante_email': forms.EmailInput(
                attrs={'placeholder': 'nombre@empresa.com'}
            ),
        }
        labels = {
            'tipo_solicitud': 'Que necesitas',
            'categoria': 'Categoria',
            'area_solicitante': 'Area',
            'titulo': 'Titulo',
            'descripcion': 'Descripcion',
            'solicitante_nombre': 'Tu nombre',
            'solicitante_email': 'Tu correo',
        }
        error_messages = {
            'titulo': {'required': 'Escribe un titulo breve para tu solicitud.'},
            'descripcion': {
                'required': 'Cuentanos que pasa para poder ayudarte mas rapido.'
            },
            'solicitante_nombre': {'required': 'Necesitamos tu nombre para contactarte.'},
            'solicitante_email': {
                'required': 'Necesitamos tu correo para avisarte del avance.',
                'invalid': 'Ese correo no parece valido, revisalo.',
            },
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # El modelo no define un default para tipo_solicitud, asi que Django
        # agrega una opcion en blanco automaticamente; la quitamos porque con
        # RadioSelect queda marcada por defecto en vez de forzar una eleccion.
        # Solo los tipos de usuario: los internos (proyecto, tarea programada)
        # los crea el equipo de TI desde el panel.
        self.fields['tipo_solicitud'].choices = [
            (valor, etiqueta)
            for valor, etiqueta in Ticket.TipoSolicitud.choices
            if valor in Ticket.TIPOS_USUARIO
        ]
        # En el modelo son opcionales (las actividades internas no tienen
        # solicitante), pero en el formulario publico son obligatorios.
        self.fields['solicitante_nombre'].required = True
        self.fields['solicitante_email'].required = True
        self.fields['categoria'].queryset = Categoria.objects.order_by('nombre')
        self.fields['categoria'].empty_label = 'Selecciona una categoria'
        self.fields['area_solicitante'].queryset = AreaSolicitante.objects.order_by('nombre')
        self.fields['area_solicitante'].empty_label = 'Selecciona tu area'


class TicketGestionForm(forms.ModelForm):
    comentario = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'rows': 2}),
        label='Comentario del cambio (opcional)',
        help_text='Se guarda en el historial junto con el cambio de estado.',
    )

    class Meta:
        model = Ticket
        fields = [
            'estado',
            'agente_asignado',
            'fecha_compromiso',
            'proyecto',
            'proveedor',
            'caso_proveedor',
            'solucion_aplicada',
        ]
        widgets = {
            'fecha_compromiso': FECHA,
            'solucion_aplicada': forms.Textarea(
                attrs={
                    'rows': 5,
                    'placeholder': 'Describe la solucion aplicada (queda disponible para la base de conocimiento).',
                }
            ),
        }
        labels = {
            'estado': 'Estado',
            'agente_asignado': 'Asignado a',
            'fecha_compromiso': 'Fecha compromiso',
            'proyecto': 'Proyecto',
            'proveedor': 'Proveedor',
            'caso_proveedor': 'N° de caso del proveedor',
            'solucion_aplicada': 'Solucion aplicada',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _configurar_relaciones(self)


def _configurar_relaciones(form):
    """Querysets y etiquetas vacias comunes a los formularios internos del panel."""
    form.fields['agente_asignado'].queryset = Agente.objects.filter(activo=True).select_related('usuario')
    form.fields['agente_asignado'].empty_label = 'Sin asignar'
    form.fields['proyecto'].queryset = Proyecto.objects.exclude(estado=Proyecto.Estado.CERRADO)
    form.fields['proyecto'].empty_label = 'Sin proyecto'
    form.fields['proveedor'].queryset = Proveedor.objects.filter(activo=True)
    form.fields['proveedor'].empty_label = 'Sin proveedor'


class TicketInternoForm(forms.ModelForm):
    """Actividad creada por TI desde el panel (proyecto, seguimiento a proveedor, etc.)."""

    class Meta:
        model = Ticket
        fields = [
            'tipo_solicitud',
            'titulo',
            'descripcion',
            'categoria',
            'area_solicitante',
            'prioridad',
            'agente_asignado',
            'fecha_compromiso',
            'proyecto',
            'proveedor',
            'caso_proveedor',
        ]
        widgets = {
            'descripcion': forms.Textarea(attrs={'rows': 4}),
            'fecha_compromiso': FECHA,
        }
        labels = {
            'tipo_solicitud': 'Tipo',
            'titulo': 'Titulo',
            'descripcion': 'Descripcion',
            'categoria': 'Categoria',
            'area_solicitante': 'Area involucrada',
            'prioridad': 'Prioridad',
            'agente_asignado': 'Asignado a',
            'fecha_compromiso': 'Fecha compromiso',
            'proyecto': 'Proyecto',
            'proveedor': 'Proveedor',
            'caso_proveedor': 'N° de caso del proveedor',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tipo_solicitud'].choices = Ticket.TipoSolicitud.choices
        _configurar_relaciones(self)

    def clean(self):
        datos = super().clean()
        if datos.get('tipo_solicitud') == Ticket.TipoSolicitud.PROYECTO and not datos.get('proyecto'):
            self.add_error('proyecto', 'Una actividad de proyecto debe indicar a que proyecto pertenece.')
        return datos


class NotaTicketForm(forms.ModelForm):
    class Meta:
        model = NotaTicket
        fields = ['texto']
        widgets = {
            'texto': forms.Textarea(
                attrs={'rows': 2, 'placeholder': 'Ej: Llame al proveedor, quedo de responder el viernes.'}
            )
        }
        labels = {'texto': 'Nueva nota'}


class EscalamientoForm(forms.ModelForm):
    class Meta:
        model = Escalamiento
        fields = ['area', 'responsable_nombre', 'responsable_email', 'motivo', 'fecha_compromiso']
        widgets = {
            'motivo': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Que necesitas que haga el area.'}),
            'fecha_compromiso': FECHA,
        }
        labels = {
            'area': 'Area',
            'responsable_nombre': 'Responsable',
            'responsable_email': 'Correo del responsable',
            'motivo': 'Motivo',
            'fecha_compromiso': 'Responder antes de',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['area'].empty_label = 'Selecciona el area'


class RespuestaEscalamientoForm(forms.Form):
    escalamiento_id = forms.IntegerField(widget=forms.HiddenInput)
    respuesta = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 2, 'placeholder': 'Que respondio el area.'}),
        label='Respuesta del area',
    )


class EncuestaCSATForm(forms.ModelForm):
    class Meta:
        model = EncuestaCSAT
        fields = ['calificacion', 'comentario']
        widgets = {
            'calificacion': forms.RadioSelect,
            'comentario': forms.Textarea(
                attrs={'rows': 3, 'placeholder': 'Cuentanos mas (opcional).'}
            ),
        }
        labels = {'calificacion': 'Tu calificacion', 'comentario': 'Comentario'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Igual que con tipo_solicitud: el campo es nullable en el modelo
        # (hasta que se responde), asi que Django agregaria una opcion en
        # blanco. La sacamos y forzamos a elegir una estrella.
        self.fields['calificacion'].choices = list(reversed(EncuestaCSAT.Calificacion.choices))
        self.fields['calificacion'].required = True
