"""AI 相談を使える人と、外部送信への同意。"""

from __future__ import annotations

from django.contrib.auth.models import AnonymousUser
from django.utils import timezone

from apps.accounts.models import User

from .llm import is_enabled

# 送る内容や送り先を変えたら、この値も変える（全員にもう一度同意してもらう）
CONSENT_VERSION = "2027-01-01"


def can_use(user: User | AnonymousUser) -> bool:
    """新規登録は誰でもできるため、管理者のほかは、管理画面で許可した人だけが使える。"""
    return bool(
        is_enabled()
        and isinstance(user, User)
        and user.is_active
        and (user.is_superuser or user.ai_chat_allowed)
    )


def has_consented(user: User) -> bool:
    return user.ai_consent_version == CONSENT_VERSION


def give_consent(user: User) -> None:
    user.ai_consent_version = CONSENT_VERSION
    user.ai_consented_at = timezone.now()
    user.save(update_fields=["ai_consent_version", "ai_consented_at"])


def withdraw_consent(user: User) -> None:
    user.ai_consent_version = ""
    user.ai_consented_at = None
    user.save(update_fields=["ai_consent_version", "ai_consented_at"])
