"""AI 相談への入口を出すかどうかをテンプレートへ渡す。"""

from __future__ import annotations

from django.http import HttpRequest

from .services.access import can_use


def assistant(request: HttpRequest) -> dict[str, bool]:
    # 管理画面以外のエラーページなど、request.user が無い場面でも使われる
    user = getattr(request, "user", None)
    return {"assistant_enabled": user is not None and can_use(user)}
