"""AI 相談の利用量。質問や答えの文章は残さない。"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class AssistantUsage(models.Model):
    """利用者ごと・1 日ごとの利用量。回数の制限と、管理画面での確認に使う。"""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="assistant_usages",
        verbose_name="ユーザー",
    )
    day = models.DateField("利用日", help_text="毎朝 9 時（日本時間）に切り替わります。")
    questions = models.PositiveIntegerField("質問の回数", default=0)
    input_tokens = models.PositiveIntegerField("入力トークン", default=0)
    output_tokens = models.PositiveIntegerField("出力トークン", default=0)

    class Meta:
        verbose_name = "AI 相談の利用量"
        verbose_name_plural = "AI 相談の利用量"
        ordering = ("-day", "user")
        constraints = [
            models.UniqueConstraint(fields=("user", "day"), name="uniq_assistant_usage_user_day")
        ]
        indexes = [models.Index(fields=("day",), name="assistant_usage_day_idx")]

    def __str__(self) -> str:
        return f"{self.day} {self.user} {self.questions} 回"
