"""AI 相談の URL。"""

from __future__ import annotations

from django.urls import path

from . import views

app_name = "assistant"

urlpatterns = [
    path("", views.ChatView.as_view(), name="chat"),
    path("consent/", views.ConsentView.as_view(), name="consent"),
    path("clear/", views.ClearView.as_view(), name="clear"),
    path("drafts/<str:draft_id>/", views.DraftView.as_view(), name="draft"),
]
