"""Example service API: submit a task to the echo engine and read it back.

The view stays thin and talks only to the engine via the registry, which is exactly the
shape a real service (for example a Python runner) would have.
"""

from rest_framework import status as http
from rest_framework.response import Response
from rest_framework.views import APIView

from backend.common.exceptions import NotFound
from backend.engines.echo import ENGINE_ID
from backend.engines.registry import get_engine


class HelloTasksView(APIView):
    def post(self, request):
        handle = get_engine(ENGINE_ID).submit(
            request.data if isinstance(request.data, dict) else {}
        )
        return Response({"handle": handle}, status=http.HTTP_201_CREATED)


class HelloTaskView(APIView):
    def get(self, request, handle: str):
        engine = get_engine(ENGINE_ID)
        try:
            task = engine.status(handle)
        except KeyError:
            raise NotFound("Task not found.") from None
        return Response(
            {
                "handle": handle,
                "state": str(task.state),
                "error": task.error,
                "result": engine.result(handle),
            }
        )
