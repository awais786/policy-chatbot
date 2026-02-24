"""
URL patterns for the widget API (mounted at widget/).
"""

from django.urls import path
from django.views.generic import TemplateView

from apps.widget.api.views import widget_chat, widget_init

app_name = 'widget'

urlpatterns = [
    path('init/', widget_init, name='widget-init'),
    path('chat/', widget_chat, name='widget-chat'),
    path('demo/', TemplateView.as_view(template_name='widget/demo.html'), name='widget-demo'),
]
