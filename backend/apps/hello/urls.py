from django.urls import path

from backend.apps.hello import views

urlpatterns = [
    path("tasks/", views.HelloTasksView.as_view(), name="hello-tasks"),
    path("tasks/<str:handle>/", views.HelloTaskView.as_view(), name="hello-task"),
]
