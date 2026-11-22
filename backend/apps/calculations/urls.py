from django.urls import path

from backend.apps.calculations import views

urlpatterns = [
    path("", views.CalculationListView.as_view(), name="calculation-list"),
    path("<str:calculation_id>/", views.CalculationDetailView.as_view(), name="calculation-detail"),
]
