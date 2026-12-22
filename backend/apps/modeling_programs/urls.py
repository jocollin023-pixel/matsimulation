from django.urls import path

from backend.apps.modeling_programs import views

urlpatterns = [
    path("", views.ProgramListView.as_view(), name="program-list"),
    path(
        "<slug:program_id>/", views.ProgramDetailView.as_view(), name="program-detail"
    ),
    path(
        "<slug:program_id>/properties/",
        views.ProgramPropertiesView.as_view(),
        name="program-properties",
    ),
    path(
        "<slug:program_id>/methods/",
        views.ProgramMethodsView.as_view(),
        name="program-methods",
    ),
    path(
        "<slug:program_id>/profiles/",
        views.ProgramProfilesView.as_view(),
        name="program-profiles",
    ),
    path(
        "<slug:program_id>/parameters/",
        views.ProgramParametersView.as_view(),
        name="program-parameters",
    ),
    path(
        "<slug:program_id>/parameters/<slug:property_id>/",
        views.PropertyParametersView.as_view(),
        name="property-parameters",
    ),
]
