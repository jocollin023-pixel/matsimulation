from django.urls import path

from backend.apps.administration import views
from backend.apps.cluster.views import AdminClusterNodesView

urlpatterns = [
    path("calculations/reconcile/", views.ReconcileCalculationsView.as_view(), name="admin-reconcile"),
    path("cluster/nodes/", AdminClusterNodesView.as_view(), name="admin-cluster-nodes"),
]
