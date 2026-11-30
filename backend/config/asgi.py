"""ASGI entry point: HTTP (the same Django app as wsgi.py) and the Python Lab's WebSockets.

Production runs gunicorn/waitress (WSGI) for the REST API and daphne for WebSockets:

    daphne -b 127.0.0.1 -p 8001 backend.config.asgi:application

with the reverse proxy sending ``/ws/`` to port 8001. In development ``manage.py runserver`` serves
both (``daphne`` is in INSTALLED_APPS).
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.config.settings")
django_asgi_app = get_asgi_application()          # set up Django before importing consumers

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402

from backend.apps.pylab.routing import websocket_urlpatterns  # noqa: E402
from backend.services.registry import load_services  # noqa: E402

load_services()                                     # registers the engines (as wsgi.py's first request does)

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": URLRouter(websocket_urlpatterns),
})
