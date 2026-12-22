"""WebSocket routes of the Python Lab (mounted by backend/config/asgi.py)."""

from django.urls import re_path

from backend.apps.pylab.consumers import NotebookConsumer

websocket_urlpatterns = [
    re_path(
        r"^ws/pylab/(?P<notebook_id>nb-[A-Za-z0-9]{1,40})/$", NotebookConsumer.as_asgi()
    ),
]
