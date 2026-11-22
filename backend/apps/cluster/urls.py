from django.urls import path

from backend.apps.cluster import views

urlpatterns = [
    path("summary/", views.ClusterSummaryView.as_view(), name="cluster-summary"),
]
