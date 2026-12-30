"""起動時の準備。最初に画面を開いた人を待たせないよう、時間のかかる読み込みを先に済ませる。"""

from __future__ import annotations

import logging

from django.conf import settings
from django.core.files.storage import default_storage
from django.template.loader import get_template
from django.urls import reverse

logger = logging.getLogger(__name__)


def warm_up() -> None:
    """URL・テンプレート・写真の保存先を読み込む。

    gunicorn の ``--preload`` によりワーカーを分ける前に実行されるので、
    ワーカーに引き継げない DB や外部への通信はここでは行わない。
    """
    try:
        reverse("bonsai:home")
        root = settings.BASE_DIR / "templates"
        for path in sorted(root.rglob("*.html")):
            get_template(path.relative_to(root).as_posix())
        # 署名付き URL は手元の計算だけで作れる（通信はしない）
        default_storage.url("warmup.jpg")
    except Exception:
        # 準備できなくても画面は表示できる。起動は止めない
        logger.exception("起動時の準備に失敗しました")
