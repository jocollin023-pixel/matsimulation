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


class _ListQuerySerializer(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, default=20)


class NotificationListView(APIView):
    """GET /api/v1/notifications/?page=&page_size= - newest first, with the total
    count and the number of unread notifications."""

    def get(self, request):
        query = _ListQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        page, page_size = (
            query.validated_data["page"],
            query.validated_data["page_size"],
        )
        repo = NotificationRepository()
        user_id = request.user.id
        documents = repo.list_for_user(
            user_id, limit=page_size, skip=(page - 1) * page_size
        )
        return Response(
            {
                "results": [to_public(d) for d in documents],
                "count": repo.count_for_user(user_id),
                "page": page,
                "page_size": page_size,
                "unread": repo.unread_count(user_id),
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
