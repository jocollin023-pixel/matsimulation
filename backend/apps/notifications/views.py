"""Notification endpoints: list the user's notifications and mark them read.

Notifications are created by the calculations app when a calculation reaches a final
state.
"""

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.notifications.repository import NotificationRepository, to_public


class _MarkReadSerializer(serializers.Serializer):
    ids = serializers.ListField(
        child=serializers.CharField(max_length=24), max_length=200, required=False
    )


class NotificationListView(APIView):
    def get(self, request):
        repo = NotificationRepository()
        return Response(
            {
                "results": [to_public(d) for d in repo.list_for_user(request.user.id)],
                "unread": repo.unread_count(request.user.id),
            }
        )


class NotificationMarkReadView(APIView):
    def post(self, request):
        s = _MarkReadSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        updated = NotificationRepository().mark_read(
            request.user.id, s.validated_data.get("ids")
        )
        return Response({"updated": updated})
