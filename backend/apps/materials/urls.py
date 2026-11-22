from django.urls import path

from backend.apps.materials import views

# Note: GET search/ (external materials databases) is planned; it needs an API key decision.
urlpatterns = [
    path("", views.MaterialListView.as_view(), name="material-list"),
    path("upload/", views.MaterialUploadView.as_view(), name="material-upload"),
    path("<str:material_id>/", views.MaterialDetailView.as_view(), name="material-detail"),
    path("<str:material_id>/structure/", views.MaterialStructureView.as_view(), name="material-structure"),
    path("<str:material_id>/scene/", views.MaterialSceneView.as_view(), name="material-scene"),
]
