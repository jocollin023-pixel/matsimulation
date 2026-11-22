from django.urls import path

from backend.apps.calculations import views
from backend.apps.cluster.views import CalculationResourceUsageView

urlpatterns = [
    path("", views.CalculationListView.as_view(), name="calculation-list"),
    path("validate/", views.CalculationValidateView.as_view(), name="calculation-validate"),
    path("estimate/", views.CalculationEstimateView.as_view(), name="calculation-estimate"),
    path("plan/", views.CalculationPlanView.as_view(), name="calculation-plan"),
    path("submit/", views.CalculationSubmitView.as_view(), name="calculation-submit"),
    path("<str:calculation_id>/", views.CalculationDetailView.as_view(), name="calculation-detail"),
    path("<str:calculation_id>/cancel/", views.CalculationCancelView.as_view(), name="calculation-cancel"),
    path("<str:calculation_id>/retry/", views.CalculationRetryView.as_view(), name="calculation-retry"),
    path("<str:calculation_id>/resource-usage/", CalculationResourceUsageView.as_view(),
         name="calculation-resource-usage"),
]
