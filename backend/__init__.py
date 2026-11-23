"""Django REST backend (webapp.md 3.2). No ORM; MongoDB via PyMongo only.

Layers, from the outside in (an arrow means "may import"):

    config/            settings, URL routing, WSGI
       |
    apps/<feature>/    HTTP API: views -> services -> repositories (Django + DRF)
       |          \
       |           common/   env helpers, errors, permissions, throttling, time
       v
    workflow_engine/   planning, program adapters (atomate2 flows), status mapping,
       |               result normalization. No Django.
       v
    integrations/      MongoDB, jobflow-remote, SLURM (read-only). No Django.

``shared/`` (stdlib only, enums) may be imported by every layer and by the frontend.
docs/architecture.md walks through a calculation from upload to results.
"""
