"""テンプレートへテーマを渡すコンテキストプロセッサ。"""

from __future__ import annotations

from django.http import HttpRequest

from apps.common.themes import resolve_theme


def theme(request: HttpRequest) -> dict[str, object]:
    return {"theme": resolve_theme(request)}
