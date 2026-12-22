"""Feature apps of the REST API. They share one pattern (not every app needs every
file):

* ``urls.py``         routes under /api/v1/<feature>/ (mounted in
  backend/config/urls.py)
* ``views.py``        DRF views: parse the request, check permissions, call the service
  layer
* ``serializers.py``  input validation and output shapes
* ``service*.py`` / ``*_service.py`` / module per admin area: the rules; no HTTP objects
* ``repository.py``   the only code that reads or writes the feature's MongoDB
  collections

Apps:
* authentication     register, login, refresh, logout (JWT, revocable sessions)
* users              user documents and profile rules (no endpoints of its own)
* materials          structure upload and storage
* modeling_programs  the catalog as users see it (programs, properties, methods,
  parameters)
* calculations       validate/estimate/plan, submit, status sync, cancel/retry, results,
  files
* notifications, dashboard
* cluster            read-only SLURM summary and per-calculation usage
* administration     admin API: users, catalog editing, policies, reconcile, audit log
"""
