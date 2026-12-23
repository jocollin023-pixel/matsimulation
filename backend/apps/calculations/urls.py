from django.urls import path

from backend.apps.calculations import results_views as rv
from backend.apps.calculations import views
from backend.apps.cluster.views import CalculationResourceUsageView

urlpatterns = [
    path("", views.CalculationListView.as_view(), name="calculation-list"),
    path(
        "validate/",
        views.CalculationValidateView.as_view(),
        name="calculation-validate",
    ),
    path(
        "estimate/",
        views.CalculationEstimateView.as_view(),
        name="calculation-estimate",
    ),
    path("plan/", views.CalculationPlanView.as_view(), name="calculation-plan"),
    path("submit/", views.CalculationSubmitView.as_view(), name="calculation-submit"),
    # results browser and export (next.md C1); before <calculation_id>/ so the names win
    path("search/", rv.SearchView.as_view(), name="calculation-search"),
    path("export/", rv.ExportManyView.as_view(), name="calculation-export"),
    # batches (next.md C3)
    path("batches/", views.BatchListView.as_view(), name="batch-list"),
    path("batches/validate/", views.BatchValidateView.as_view(), name="batch-validate"),
    path(
        "batches/<str:batch_id>/", views.BatchDetailView.as_view(), name="batch-detail"
    ),
    path(
        "batches/<str:batch_id>/cancel/",
        views.BatchCancelView.as_view(),
        name="batch-cancel",
    ),
    path(
        "batches/<str:batch_id>/retry/",
        views.BatchRetryView.as_view(),
        name="batch-retry",
    ),
    path(
        "<str:calculation_id>/",
        views.CalculationDetailView.as_view(),
        name="calculation-detail",
    ),
    path(
        "<str:calculation_id>/cancel/",
        views.CalculationCancelView.as_view(),
        name="calculation-cancel",
    ),
    path(
        "<str:calculation_id>/retry/",
        views.CalculationRetryView.as_view(),
        name="calculation-retry",
    ),
    path(
        "<str:calculation_id>/share/",
        views.CalculationShareView.as_view(),
        name="calculation-share",
    ),
    path(
        "<str:calculation_id>/resource-usage/",
        CalculationResourceUsageView.as_view(),
        name="calculation-resource-usage",
    ),
    # Results and files (Phase 4)
    path(
        "<str:calculation_id>/results/",
        rv.ResultsOverviewView.as_view(),
        name="calculation-results",
    ),
    path(
        "<str:calculation_id>/results/<str:kind>/",
        rv.ResultKindView.as_view(),
        name="calculation-result-kind",
    ),
    path(
        "<str:calculation_id>/structures/",
        rv.StructuresView.as_view(),
        name="calculation-structures",
    ),
    path(
        "<str:calculation_id>/export/",
        rv.ExportOneView.as_view(),
        name="calculation-export-one",
    ),
    path(
        "<str:calculation_id>/bands/",
        rv.ResultKindView.as_view(kind="band_structure"),
        name="calculation-bands",
    ),
    path(
        "<str:calculation_id>/dos/",
        rv.ResultKindView.as_view(kind="dos"),
        name="calculation-dos",
    ),
    path(
        "<str:calculation_id>/files/", rv.FilesView.as_view(), name="calculation-files"
    ),
    path(
        "<str:calculation_id>/files/<str:file_id>/",
        rv.FileDetailView.as_view(),
        name="calculation-file-detail",
    ),
    path(
        "<str:calculation_id>/files/<str:file_id>/folder/",
        rv.FolderDeleteView.as_view(),
        name="calculation-folder-delete",
    ),
    path(
        "<str:calculation_id>/files/<str:file_id>/download/",
        rv.FileDownloadView.as_view(),
        name="calculation-file-download",
    ),
]
