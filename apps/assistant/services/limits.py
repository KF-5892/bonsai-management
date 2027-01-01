"""AI 相談の回数制限。

- 1 人あたり: 1 日の質問の回数
- アプリ全体: 1 日の消費量（Cloudflare の無料枠の手前で止める）
- 同時: AI の返事を待つ質問の数（待つあいだ、サーバーの処理枠を 1 つ使い続けるため）

1 日の区切りは Cloudflare の無料枠と同じ 0:00 UTC（日本時間の朝 9 時）。
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date

from django.conf import settings
from django.db.models import F, Sum
from django.utils import timezone

from apps.accounts.models import User

from ..models import AssistantUsage
from .llm import AssistantError, DailyLimitReached, Usage

# GLM-4.7-Flash の消費量（100 万トークンあたりのニューロン）
NEURONS_IN, NEURONS_OUT = 5_500, 36_400

# 本番は 1 プロセス 4 スレッド（docker/gunicorn.conf.py）。残りを普通の画面のために空けておく
MAX_CONCURRENT = 2
_slots = threading.BoundedSemaphore(MAX_CONCURRENT)


def neurons(input_tokens: int, output_tokens: int) -> float:
    return (input_tokens * NEURONS_IN + output_tokens * NEURONS_OUT) / 1_000_000


def quota_day() -> date:
    return timezone.now().astimezone(UTC).date()


def remaining_questions(user: User) -> int:
    used = (
        AssistantUsage.objects.filter(user=user, day=quota_day())
        .values_list("questions", flat=True)
        .first()
    )
    return max(settings.AI_CHAT_DAILY_QUESTIONS - (used or 0), 0)


@contextmanager
def question_slot(user: User) -> Iterator[Usage]:
    """質問 1 回分の枠を取り、終わったら使った量を書き残す（途中で失敗しても残す）。"""
    if not _slots.acquire(blocking=False):
        raise AssistantError("ほかの質問に答えています。少し待ってからもう一度お試しください。")
    try:
        row = _count_question(user)
        usage = Usage()
        try:
            yield usage
        finally:
            AssistantUsage.objects.filter(pk=row.pk).update(
                input_tokens=F("input_tokens") + usage.input_tokens,
                output_tokens=F("output_tokens") + usage.output_tokens,
            )
    finally:
        _slots.release()


def _count_question(user: User) -> AssistantUsage:
    day = quota_day()
    total = AssistantUsage.objects.filter(day=day).aggregate(
        sent=Sum("input_tokens", default=0), received=Sum("output_tokens", default=0)
    )
    if neurons(total["sent"], total["received"]) >= settings.AI_CHAT_DAILY_NEURONS:
        raise DailyLimitReached
    row, _ = AssistantUsage.objects.get_or_create(user=user, day=day)
    # 続けて送られても上限を超えないよう、確認と加算を 1 回の更新で行う
    limit = settings.AI_CHAT_DAILY_QUESTIONS
    counted = AssistantUsage.objects.filter(pk=row.pk, questions__lt=limit).update(
        questions=F("questions") + 1
    )
    if not counted:
        raise AssistantError(f"1 日に質問できるのは {limit} 回までです（毎朝 9 時に戻ります）。")
    return row
