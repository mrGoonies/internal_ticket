from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

app_name = 'tickets'

urlpatterns = [
    path('', views.crear_ticket, name='crear_ticket'),
    path('gracias/', views.ticket_creado, name='ticket_creado'),
    path(
        'panel/login/',
        auth_views.LoginView.as_view(template_name='tickets/login.html'),
        name='login',
    ),
    path('panel/logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('panel/', views.lista_tickets, name='lista_tickets'),
    path('panel/kpi/', views.panel_kpi, name='panel_kpi'),
    path('panel/kpi/pdf/', views.panel_kpi_pdf, name='panel_kpi_pdf'),
    # Deben ir antes de panel/<codigo>/, que captura cualquier segmento.
    path('panel/nueva/', views.crear_actividad, name='crear_actividad'),
    path('panel/proyectos/', views.lista_proyectos, name='lista_proyectos'),
    path('panel/proyectos/<int:pk>/', views.detalle_proyecto, name='detalle_proyecto'),
    path('panel/proveedores/', views.lista_proveedores, name='lista_proveedores'),
    path('panel/tareas/', views.lista_tareas, name='lista_tareas'),
    path('panel/<str:codigo>/', views.detalle_ticket, name='detalle_ticket'),
    path('encuesta/<uuid:token>/', views.responder_encuesta, name='responder_encuesta'),
]
