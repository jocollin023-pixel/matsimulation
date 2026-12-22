"""Django REST backend (webapp.md 3.2). No ORM; MongoDB via PyMongo only.

Layers, from the outside in (an arrow means "may import"):

    config/            settings, URL routing, WSGI
       |
    apps/<feature>/    HTTP API: views -> services -> repositories (Django + DRF)
       |          \
       |           common/   env helpers, errors, permissions, throttling, time
       v
    services/          service registry: which features are mounted, their engines and
                       nav
       |
    engines/           execution engines, one package each, one contract
                       (engines/base.py).
       |               No Django.
       |   workflow/        planning, program adapters (atomate2 flows), custom
           workflows,
       |                    status mapping, result normalization
       |   jobflow_remote/  runs jobflow flows on the SLURM cluster
       |   jupyter/         Python Lab: Jupyter Server + IPython kernels on the backend
           host
       |   echo/            in-memory example TaskEngine (tests and docs)
       v
    integrations/      MongoDB, jobflow-remote, SLURM (read-only). No Django.

``shared/`` (stdlib only, enums) may be imported by every layer and by the frontend.
docs/project overview/architecture.md walks through a calculation from upload to
results.
"""
