from django.urls import path

from backend.apps.calculations import views

urlpatterns = [
    path("", views.CalculationListView.as_view(), name="calculation-list"),
    path("validate/", views.CalculationValidateView.as_view(), name="calculation-validate"),
    path("estimate/", views.CalculationEstimateView.as_view(), name="calculation-estimate"),
    path("<str:calculation_id>/", views.CalculationDetailView.as_view(), name="calculation-detail"),
]
