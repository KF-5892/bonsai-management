"""schedules アプリ URL ルーティング。"""

from __future__ import annotations

from django.urls import path

from . import views

app_name = "schedules"

urlpatterns = [
    path("", views.ScheduleListView.as_view(), name="list"),
    path("year/", views.YearlyScheduleView.as_view(), name="year"),
    path("viewing/", views.ViewingCalendarView.as_view(), name="viewing"),
    path("review/", views.MonthlyReviewView.as_view(), name="review"),
    path("export/", views.TodoExportView.as_view(), name="export"),
    path("new/", views.CareScheduleCreateView.as_view(), name="create"),
    path("<str:pk>/edit/", views.CareScheduleUpdateView.as_view(), name="edit"),
    path("<str:pk>/delete/", views.CareScheduleDeleteView.as_view(), name="delete"),
    path("todos/bulk-status/", views.TodoBulkStatusView.as_view(), name="todo_bulk_status"),
    path(
        "todos/<str:source_type>/<path:source_ref>/status/",
        views.TodoStatusView.as_view(),
        name="todo_status",
    ),
    path(
        "todos/<str:source_type>/<path:source_ref>/complete/",
        views.TodoCompleteRedirectView.as_view(),
        name="todo_complete",
    ),
]
