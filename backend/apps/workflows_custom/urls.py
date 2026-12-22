from django.urls import path

from backend.apps.workflows_custom import views

urlpatterns = [
    path("", views.WorkflowsView.as_view(), name="custom-workflows"),
    path("templates/", views.TemplatesView.as_view(), name="custom-workflow-templates"),
    path(
        "import-structure/",
        views.ImportStructureView.as_view(),
        name="custom-workflow-import-structure",
    ),
    path("validate/", views.ValidateView.as_view(), name="custom-workflow-validate"),
    path("<str:workflow_id>/", views.WorkflowView.as_view(), name="custom-workflow"),
    path(
        "<str:workflow_id>/duplicate/",
        views.DuplicateView.as_view(),
        name="custom-workflow-duplicate",
    ),
    path(
        "<str:workflow_id>/share/",
        views.ShareView.as_view(),
        name="custom-workflow-share",
    ),
    path(
        "<str:workflow_id>/runs/", views.RunView.as_view(), name="custom-workflow-runs"
    ),
]
