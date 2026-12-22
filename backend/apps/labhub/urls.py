from django.urls import path

from backend.apps.labhub import views

urlpatterns = [
    path("status/", views.LabStatusView.as_view(), name="lab-status"),
    path("launch/", views.LabLaunchView.as_view(), name="lab-launch"),
    path("audit/", views.LabAuditView.as_view(), name="lab-audit"),
    path(
        "admin/users/<str:user_id>/hpc-account/",
        views.AdminHpcAccountView.as_view(),
        name="lab-admin-hpc-account",
    ),
    path(
        "admin/users/<str:user_id>/hpc-account/lock/",
        views.AdminHpcAccountLockView.as_view(),
        name="lab-admin-hpc-account-lock",
    ),
    path("hub/redeem/", views.HubRedeemView.as_view(), name="lab-hub-redeem"),
    path(
        "hub/users/<str:unix_username>/",
        views.HubUserView.as_view(),
        name="lab-hub-user",
    ),
    path(
        "hub/tokens/renew/",
        views.HubTokenRenewView.as_view(),
        name="lab-hub-token-renew",
    ),
    path(
        "hub/tokens/revoke/",
        views.HubTokenRevokeView.as_view(),
        name="lab-hub-token-revoke",
    ),
    path("hub/policy/", views.HubPolicyView.as_view(), name="lab-hub-policy"),
]
