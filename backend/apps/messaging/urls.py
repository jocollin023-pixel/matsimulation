from django.urls import path

from backend.apps.messaging import views

urlpatterns = [
    path(
        "conversations/",
        views.ConversationsView.as_view(),
        name="messaging-conversations",
    ),
    path(
        "conversations/<str:conversation_id>/messages/",
        views.MessagesView.as_view(),
        name="messaging-messages",
    ),
    path(
        "conversations/<str:conversation_id>/read/",
        views.MarkReadView.as_view(),
        name="messaging-read",
    ),
    path("contacts/", views.ContactsView.as_view(), name="messaging-contacts"),
    path("unread/", views.UnreadView.as_view(), name="messaging-unread"),
]
