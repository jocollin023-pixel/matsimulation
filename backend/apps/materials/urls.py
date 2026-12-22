from django.urls import path

from backend.apps.materials import views

# Import from the external materials database (next.md C4): POST import/.
urlpatterns = [
    path("", views.MaterialListView.as_view(), name="material-list"),
    path("upload/", views.MaterialUploadView.as_view(), name="material-upload"),
    path("import/", views.MaterialImportView.as_view(), name="material-import"),
    path("bulk/", views.MaterialBulkView.as_view(), name="material-bulk"),
    path(
        "<str:material_id>/", views.MaterialDetailView.as_view(), name="material-detail"
    ),
    path(
        "<str:material_id>/structure/",
        views.MaterialStructureView.as_view(),
        name="material-structure",
    ),
]
