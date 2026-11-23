"""WSGI entry point for production servers that need a module-level application object.

    waitress-serve --listen=127.0.0.1:8050 frontend.wsgi:application     (Windows)
    gunicorn "frontend.wsgi:application" -b 127.0.0.1:8050 -w 2          (Linux)
"""

from frontend.app import create_app

application = create_app().server
