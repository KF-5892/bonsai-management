"""作業ログの下書き。

AI が作れるのは下書きまで。保存は、利用者が画面で「記録する」を押したときに
``save_draft`` が既存の ``CareLogForm`` を通して行う。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.utils import timezone

from apps.bonsai.models import BonsaiPlant, TaskType
from apps.logs.forms import CareLogForm
from apps.logs.models import CareLog, HealthEvaluation, Weather
from apps.schedules.models import CompletionSourceType
from apps.schedules.services.todos import (
    Todo,
    compose_monthly_todos,
    mark_todo_done,
    nearest_occurrences,
)


class DraftError(Exception):
    """下書きの内容に問題がある。文言は AI と利用者の両方に見せる。"""


def _forms(user: AbstractBaseUser, draft: dict[str, Any]) -> list[CareLogForm]:
    forms = []
    for plant_id in draft["plants"]:
        form = CareLogForm({**draft["fields"], "bonsai": plant_id}, user=user)
        if not form.is_valid():
            errors = [
                f"{form.fields[name].label if name in form.fields else '全体'}: {' '.join(items)}"
                for name, items in form.errors.items()
            ]
            raise DraftError(" / ".join(errors))
        forms.append(form)
    if not forms:
        raise DraftError("盆栽が選ばれていません。")
    return forms


def build_draft(
    user: AbstractBaseUser, plants: list[BonsaiPlant], fields: dict[str, Any]
) -> dict[str, Any]:
    """入力を確かめて、セッションに置ける形（JSON）の下書きを作る。DB には書かない。"""
    draft = {"plants": [plant.id for plant in plants], "fields": fields}
    forms = _forms(user, draft)
    data = forms[0].cleaned_data
    performed_at: datetime = timezone.localtime(data["performed_at"])
    if performed_at > timezone.localtime():
        raise DraftError(
            "実施日時が未来です。記録できるのは済んだ作業だけです。"
            "予定の話なら下書きは作らず、調べたことをもとに相談に答えてください。"
        )

    labels = dict(TaskType.choices)
    rows = [
        ("盆栽", "、".join(plant.name for plant in plants)),
        ("作業", "・".join(str(labels[value]) for value in data["task_type"])),
        ("作業の内容", data["task_type_other"]),
        ("日時", f"{performed_at:%Y年%-m月%-d日 %H:%M}"),
        ("天候", str(Weather(data["weather"]).label) if data["weather"] else ""),
        ("気温", f"{data['temperature_c']}℃" if data["temperature_c"] is not None else ""),
        ("肥料", data["fertilizer"].name if data["fertilizer"] else ""),
        ("肥料の量", data["fertilizer_amount"]),
        ("薬剤", "、".join(item.name for item in data["pesticides"])),
        ("希釈倍率", data["pesticide_dilution"]),
        ("対象の病害虫", data["pest_target"]),
        (
            "状態評価",
            str(HealthEvaluation(data["health_evaluation"]).label)
            if data["health_evaluation"]
            else "",
        ),
        ("メモ", data["notes"]),
    ]
    todos = matching_todos(user, draft["plants"], data["task_type"], performed_at)
    return {
        **draft,
        "rows": [[label, value] for label, value in rows if value],
        "todo_titles": [
            f"{todo.bonsai_name}: {todo.title}"
            + (
                f"（{todo.period}）"
                if todo.source_type == CompletionSourceType.SCHEDULE and todo.period
                else ""
            )
            for todo in todos
        ],
    }


def matching_todos(
    user: AbstractBaseUser, plant_ids: list[str], task_types: list[str], performed_at: datetime
) -> list[Todo]:
    """同じ盆栽・同じ作業で、実施した月にまだ終わっていない「やること」。

    毎週の予定は、実施日にいちばん近い回だけを対象にする（ほかの回まで完了にしない）。
    """
    day = timezone.localtime(performed_at).date()
    todos = [
        todo
        for todo in compose_monthly_todos(user, day.replace(day=1))
        if todo.bonsai_id in plant_ids and todo.task_type in task_types
    ]
    return [todo for todo in nearest_occurrences(todos, day) if not todo.is_done]


@transaction.atomic
def save_draft(
    user: AbstractBaseUser, draft: dict[str, Any], *, complete_todos: bool
) -> list[CareLog]:
    """下書きを作業ログとして保存する。盆栽が複数なら、すべて保存するか何も保存しない。"""
    logs = []
    for form in _forms(user, draft):
        form.instance.user = user
        log = form.save()
        logs.append(log)
        if complete_todos:
            for todo in matching_todos(
                user, [log.bonsai_id], form.cleaned_data["task_type"], log.performed_at
            ):
                assert todo.completion_month is not None
                mark_todo_done(
                    user,
                    todo.source_type,
                    todo.source_ref,
                    todo.completion_month,
                    log=log,
                    bonsai=log.bonsai,
                )
    return logs
