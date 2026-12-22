from django.urls import path

from backend.apps.administration import views
from backend.apps.cluster.views import AdminClusterNodesView

urlpatterns = [
    # users (webapp.md 5.1)
    path("users/", views.AdminUsersView.as_view(), name="admin-users"),
    path(
        "users/<str:user_id>/", views.AdminUserDetailView.as_view(), name="admin-user"
    ),
    path(
        "users/<str:user_id>/reset-password/",
        views.AdminUserPasswordView.as_view(),
        name="admin-user-password",
    ),
    # catalog (5.2, 5.3) and workflows (5.5)
    path("catalog/", views.AdminCatalogView.as_view(), name="admin-catalog"),
    path(
        "catalog/programs/<str:program_id>/",
        views.AdminProgramView.as_view(),
        name="admin-program",
    ),
    path(
        "catalog/programs/<str:program_id>/<str:kind>/<str:item_id>/",
        views.AdminCatalogItemView.as_view(),
        name="admin-catalog-item",
    ),
    path("workflows/", views.AdminWorkflowsView.as_view(), name="admin-workflows"),
    # calculations (5.4) and resources (5.6, 5.7)
    path(
        "calculations/",
        views.AdminCalculationsView.as_view(),
        name="admin-calculations",
    ),
    path(
        "calculations/reconcile/",
        views.ReconcileCalculationsView.as_view(),
        name="admin-reconcile",
    ),
    # approval of users' calculations (next.md B2)
    path("approvals/", views.AdminApprovalsView.as_view(), name="admin-approvals"),
    path(
        "approvals/batches/<str:batch_id>/approve/",
        views.AdminApproveBatchView.as_view(),
        name="admin-approve-batch",
    ),
    path(
        "approvals/batches/<str:batch_id>/reject/",
        views.AdminRejectBatchView.as_view(),
        name="admin-reject-batch",
    ),
    path(
        "approvals/<str:calculation_id>/approve/",
        views.AdminApproveView.as_view(),
        name="admin-approve",
    ),
    path(
        "approvals/<str:calculation_id>/reject/",
        views.AdminRejectView.as_view(),
        name="admin-reject",
    ),
    path("usage/", views.AdminUsageReportView.as_view(), name="admin-usage"),
    # measured job resources and the estimation models fitted to them
    path("resources/", views.AdminResourceModelsView.as_view(), name="admin-resources"),
    path(
        "resources/collect/",
        views.AdminCollectUsageView.as_view(),
        name="admin-resources-collect",
    ),
    path("stats/", views.AdminStatsView.as_view(), name="admin-stats"),
    path("policies/", views.AdminPoliciesView.as_view(), name="admin-policies"),
    # cluster monitoring (5.7), read-only
    path("cluster/nodes/", AdminClusterNodesView.as_view(), name="admin-cluster-nodes"),
    path(
        "cluster/queue/",
        views.AdminClusterQueueView.as_view(),
        name="admin-cluster-queue",
    ),
    path(
        "cluster/health/",
        views.AdminClusterHealthView.as_view(),
        name="admin-cluster-health",
    ),
    path(
        "cluster/utilization/",
        views.AdminClusterUtilizationView.as_view(),
        name="admin-cluster-utilization",
    ),
    # audit logs (5.8)
    path("audit-logs/", views.AdminAuditLogView.as_view(), name="admin-audit-logs"),
]
