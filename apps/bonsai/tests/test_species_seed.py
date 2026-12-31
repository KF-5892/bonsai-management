"""品種の初期データと、稼働中の DB へ届けるマイグレーションのテスト。"""

from __future__ import annotations

import json
from importlib import import_module
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.core.management import call_command
from django.db import connection

from apps.bonsai.models import BonsaiSpecies, SpeciesCategory, TaskType

migration = import_module("apps.bonsai.migrations.0003_expand_species")
SEED = {
    e["fields"]["slug"]: e["fields"] for e in json.loads(migration.SEED.read_text(encoding="utf-8"))
}


def run() -> None:
    migration.expand_species(apps, SimpleNamespace(connection=connection))


@pytest.mark.parametrize("slug", SEED)
def test_seed_entry_is_valid(slug):
    fields = SEED[slug]
    assert fields["category"] in SpeciesCategory.values
    assert fields["description"]
    assert len(fields["monthly_tasks"]) >= 5
    for task in fields["monthly_tasks"]:
        assert task["month"] in range(1, 13)
        assert task["period"] in {"上旬", "中旬", "下旬"}
        assert task["task_type"] in TaskType.values
        assert task["description"].endswith("。")


@pytest.mark.django_db
def test_new_database_is_left_to_the_seed():
    run()
    assert not BonsaiSpecies.objects.exists()


@pytest.mark.django_db
def test_existing_database_gets_only_what_is_missing():
    call_command("loaddata", "bonsai_species_seed", verbosity=0)
    # 追加前の状態を再現する。藤は作業なし、椿は管理者が作業を登録済み、赤松は独自に登録済み
    old = ["kuromatsu", "fuji", "tsubaki"]
    BonsaiSpecies.objects.exclude(slug__in=old).delete()
    BonsaiSpecies.objects.filter(slug="fuji").update(monthly_tasks=[], description="編集した解説")
    edited = [{"month": 5, "period": "上旬", "task_type": "other", "description": "独自の作業。"}]
    BonsaiSpecies.objects.filter(slug="tsubaki").update(monthly_tasks=edited)
    BonsaiSpecies.objects.create(slug="my-red-pine", name="赤松")

    run()
    run()  # 2 回動いても変わらない

    by_slug = {s.slug: s for s in BonsaiSpecies.objects.all()}
    assert by_slug["fuji"].monthly_tasks == SEED["fuji"]["monthly_tasks"]
    assert by_slug["fuji"].description == "編集した解説"
    assert by_slug["tsubaki"].monthly_tasks == edited
    assert "akamatsu" not in by_slug  # 同じ名前の品種を二重に作らない
    assert set(by_slug) == set(SEED) - {"akamatsu"} | {"my-red-pine"}
