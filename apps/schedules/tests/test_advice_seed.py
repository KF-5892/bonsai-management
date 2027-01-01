"""月ごとの助言の追加分を、稼働中の DB に届ける処理のテスト。"""

from __future__ import annotations

import json
from collections import Counter
from importlib import import_module
from types import SimpleNamespace

import pytest
from django.apps import apps as django_apps
from django.core.management import call_command
from django.db import connection

from apps.schedules.models import MonthlyAdvice

migration = import_module("apps.schedules.migrations.0005_more_advices")


def run():
    migration.add_advices(django_apps, SimpleNamespace(connection=connection))


@pytest.mark.django_db
def test_second_advice_of_each_month_is_added_once():
    run()
    assert not MonthlyAdvice.objects.exists()  # 空の DB は bootstrap に任せる

    call_command("loaddata", "monthly_advices_seed", verbosity=0)
    assert Counter(MonthlyAdvice.objects.values_list("month", flat=True)) == dict.fromkeys(
        range(1, 13), 2
    )
    before = list(MonthlyAdvice.objects.order_by("pk").values("pk", "title", "advice_text"))
    MonthlyAdvice.objects.order_by("-pk").first().delete()
    first = MonthlyAdvice.objects.order_by("pk").first()
    MonthlyAdvice.objects.filter(pk=first.pk).update(title="編集した題名")
    unedited, edited = json.loads(migration.SEED.read_text(encoding="utf-8"))["fixes"][:2]
    MonthlyAdvice.objects.filter(pk=unedited["pk"]).update(advice_text=unedited["old"])
    MonthlyAdvice.objects.filter(pk=edited["pk"]).update(advice_text="管理者の文")
    for _ in range(2):
        run()
    assert MonthlyAdvice.objects.get(pk=edited["pk"]).advice_text == "管理者の文"
    MonthlyAdvice.objects.filter(pk=edited["pk"]).update(advice_text=edited["new"])
    after = list(MonthlyAdvice.objects.order_by("pk").values("pk", "title", "advice_text"))
    assert after[1:] == before[1:]
    assert after[0]["title"] == "編集した題名"
