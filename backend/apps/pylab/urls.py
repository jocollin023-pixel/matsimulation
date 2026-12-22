from django.urls import path, re_path

from backend.apps.pylab import views

urlpatterns = [
    path("environment/", views.EnvironmentView.as_view(), name="pylab-environment"),
    path("notebooks/", views.NotebooksView.as_view(), name="pylab-notebooks"),
    path(
        "notebooks/<str:notebook_id>/",
        views.NotebookView.as_view(),
        name="pylab-notebook",
    ),
    path(
        "notebooks/<str:notebook_id>/ticket/",
        views.TicketView.as_view(),
        name="pylab-ticket",
    ),
    path(
        "notebooks/<str:notebook_id>/restart/",
        views.RestartView.as_view(),
        name="pylab-restart",
    ),
    path(
        "notebooks/<str:notebook_id>/kernel/",
        views.KernelView.as_view(),
        name="pylab-kernel",
    ),
    path(
        "notebooks/<str:notebook_id>/files/",
        views.FilesView.as_view(),
        name="pylab-files",
    ),
    path(
        "notebooks/<str:notebook_id>/connect/",
        views.ConnectView.as_view(),
        name="pylab-connect",
    ),
    path(
        "notebooks/<str:notebook_id>/export/",
        views.ExportView.as_view(),
        name="pylab-export",
    ),
    path(
        "notebooks/<str:notebook_id>/packages/",
        views.PackagesView.as_view(),
        name="pylab-packages",
    ),
    path(
        "notebooks/<str:notebook_id>/packages/ops/<str:op_id>/",
        views.PackageOperationView.as_view(),
        name="pylab-package-op",
    ),
    path("packages/", views.PackageIndexView.as_view(), name="pylab-package-index"),
    re_path(
        r"^packages/(?P<name>[A-Za-z0-9][A-Za-z0-9._-]{0,99})/$",
        views.PackageVersionsView.as_view(),
        name="pylab-package-versions",
    ),
]
