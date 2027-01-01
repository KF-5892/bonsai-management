"""AI 相談の利用量を見る管理画面。数えるのはアプリなので、手では変えられない。"""

from __future__ import annotations

from django.contrib import admin
from django.http import HttpRequest

from .models import AssistantUsage
from .services.limits import neurons


@admin.register(AssistantUsage)
class AssistantUsageAdmin(admin.ModelAdmin):
    list_display = ("day", "user", "questions", "input_tokens", "output_tokens", "used_neurons")
    list_select_related = ("user",)
    list_filter = ("day",)
    search_fields = ("user__email", "user__display_name")

    @admin.display(description="ニューロン（概算）")
    def used_neurons(self, usage: AssistantUsage) -> str:
        return f"{neurons(usage.input_tokens, usage.output_tokens):,.0f}"

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:
        return False
