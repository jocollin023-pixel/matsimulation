"""Messaging API (next.md B3). Thin views: the rules are in messaging_service."""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.messaging import messaging_service as svc
from backend.common.throttling import MessageThrottle, UserRateThrottle


def _data(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


class ConversationsView(APIView):
    throttle_classes = [UserRateThrottle, MessageThrottle]

    def get(self, request):
        return Response(svc.list_conversations(request.user))

    def post(self, request):
        data = _data(request)
        body = svc.start(
            request.user,
            data.get("recipient"),
            data.get("body"),
            data.get("calculation_id"),
        )
        return Response(body, status=status.HTTP_201_CREATED)


class MessagesView(APIView):
    throttle_classes = [UserRateThrottle, MessageThrottle]

    def get(self, request, conversation_id: str):
        q = request.query_params
        return Response(
            svc.messages(
                request.user,
                conversation_id,
                before=q.get("before"),
                limit=q.get("limit", svc.PAGE_SIZE),
            )
        )

    def post(self, request, conversation_id: str):
        message = svc.reply(request.user, conversation_id, _data(request).get("body"))
        return Response({"message": message}, status=status.HTTP_201_CREATED)


class MarkReadView(APIView):
    def post(self, request, conversation_id: str):
        svc.mark_read(request.user, conversation_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ContactsView(APIView):
    def get(self, request):
        return Response(
            {
                "results": svc.contacts(
                    request.user, request.query_params.get("search", "")
                )
            }
        )


class UnreadView(APIView):
    def get(self, request):
        return Response({"unread": svc.unread(request.user)})
