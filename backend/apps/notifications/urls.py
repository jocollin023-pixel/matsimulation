from django.urls import path

from backend.apps.notifications import views

urlpatterns = [
    path("", views.NotificationListView.as_view(), name="notification-list"),
    path(
        "mark-read/",
        views.NotificationMarkReadView.as_view(),
        name="notification-mark-read",
    ),
]
