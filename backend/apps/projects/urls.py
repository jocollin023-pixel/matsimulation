from django.urls import path

from backend.apps.projects import views

urlpatterns = [
    path("", views.ProjectListView.as_view(), name="project-list"),
    path("<str:project_id>/", views.ProjectDetailView.as_view(), name="project-detail"),
    path(
        "<str:project_id>/jobs/", views.ProjectJobsView.as_view(), name="project-jobs"
    ),
]
