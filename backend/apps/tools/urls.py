from django.urls import path

from backend.apps.tools import views

urlpatterns = [
    path("structure/parse/", views.ParseView.as_view(), name="tools-parse"),
    path("structure/transform/", views.TransformView.as_view(), name="tools-transform"),
    path("structure/export/", views.ExportView.as_view(), name="tools-export"),
    path("structure/save/", views.SaveMaterialView.as_view(), name="tools-save"),
    path("plot/parse/", views.PlotParseView.as_view(), name="tools-plot"),
]
