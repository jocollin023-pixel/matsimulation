from django.urls import path

from backend.apps.pylab import views

urlpatterns = [
    path("environment/", views.EnvironmentView.as_view(), name="pylab-environment"),
    path("notebooks/", views.NotebooksView.as_view(), name="pylab-notebooks"),
    path("notebooks/<str:notebook_id>/", views.NotebookView.as_view(), name="pylab-notebook"),
    path("notebooks/<str:notebook_id>/execute/", views.ExecuteView.as_view(), name="pylab-execute"),
    path("notebooks/<str:notebook_id>/restart/", views.RestartView.as_view(), name="pylab-restart"),
    path("notebooks/<str:notebook_id>/kernel/", views.KernelView.as_view(), name="pylab-kernel"),
    path("notebooks/<str:notebook_id>/files/", views.FilesView.as_view(), name="pylab-files"),
    path("notebooks/<str:notebook_id>/connect/", views.ConnectView.as_view(), name="pylab-connect"),
    path("notebooks/<str:notebook_id>/export/", views.ExportView.as_view(), name="pylab-export"),
]
