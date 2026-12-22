"""WSGI entry point for production servers that need a module-level application object.

waitress-serve --listen=127.0.0.1:8050 frontend.wsgi:application     (Windows)
gunicorn -c deploy/gunicorn/frontend.conf.py frontend.wsgi:application   (Linux;
workers, threads and
                                                                          the bind
                                                                          address are in
                                                                          the config)
"""

from frontend.app import create_app

application = create_app().server
