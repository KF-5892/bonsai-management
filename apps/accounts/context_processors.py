"""テンプレートへテーマと、パスワード再設定の可否を渡すコンテキストプロセッサ。"""

from __future__ import annotations

from django.conf import settings
from django.http import HttpRequest

from apps.common.themes import resolve_theme


def theme(request: HttpRequest) -> dict[str, object]:
    return {"theme": resolve_theme(request)}


def password_reset(request: HttpRequest) -> dict[str, object]:
    return {"password_reset_enabled": settings.PASSWORD_RESET_ENABLED}
