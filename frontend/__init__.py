"""Dash frontend (webapp.md 3.1). Talks only to the Django REST API, never to MongoDB.

* ``app.py``         app factory: Flask server, security headers, page registration
* ``pages/``         one layout per URL (static structure, ids)
* ``callbacks/``     behaviour: each callback calls the API and renders components
* ``components/``    reusable rendering functions (tables, plots, structure viewer)
* ``api_client/``    the HTTP client for the REST API (JWT refresh included)
* ``session.py``     JWT pair kept server-side in the signed session cookie
* ``layouts/``       navbar and page shell; ``assets/`` CSS
"""
