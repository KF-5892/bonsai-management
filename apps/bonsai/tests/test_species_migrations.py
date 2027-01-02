"""品種を JSON で持っていた頃の DB を、最新まで移行するテスト。

DB を実際に古い形へ戻してから進める。0003（品種の追加）、0005（表への移し替え）、
schedules.0004（完了の結び直し）、0006（JSON の列の削除）を続けて確かめる。
"""

from __future__ import annotations

import json
from datetime import date
from importlib import import_module
from types import SimpleNamespace

import pytest
from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from apps.bonsai.models import BonsaiSpecies, SpeciesTask, SpeciesViewingSeason
from apps.bonsai.species_ids import species_task_id
from apps.schedules.models import CareScheduleCompletion

BEFORE = [("bonsai", "0002_viewing_seasons_region"), ("schedules", "0003_todo_status_in_progress")]
APRIL = date(2026, 4, 1)


def migrate(targets):
    executor = MigrationExecutor(connection)
    executor.migrate(targets)
    return MigrationExecutor(connection).loader.project_state(targets).apps


def migrate_to_latest():
    migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())


@pytest.fixture
def old_apps(transactional_db):
    """JSON の列だけがある、0003 より前の DB。"""
    try:
        yield migrate(BEFORE)
    finally:
        migrate_to_latest()


@pytest.fixture
def frozen():
    seed = import_module("apps.bonsai.migrations.0003_expand_species").SEED
    return {e["fields"]["slug"]: e for e in json.loads(seed.read_text(encoding="utf-8"))}


@pytest.fixture
def expansion():
    seed = import_module("apps.bonsai.migrations.0007_expand_tasks").SEED
    return json.loads(seed.read_text(encoding="utf-8"))


def rows(slugs):
    return [
        list(model.objects.filter(species__slug__in=slugs).order_by("id").values())
        for model in (SpeciesTask, SpeciesViewingSeason)
    ]


def test_new_database_is_left_to_the_seed(old_apps):
    migrate_to_latest()
    assert not BonsaiSpecies.objects.exists()
    assert not SpeciesTask.objects.exists()


def test_running_database_keeps_its_data(old_apps, frozen, expansion):
    Species = old_apps.get_model("bonsai", "BonsaiSpecies")

    def add(slug, **changes):
        fields = {
            k: v for k, v in frozen[slug]["fields"].items() if k not in {"created_at", "updated_at"}
        }
        return Species.objects.create(pk=frozen[slug]["pk"], **fields | changes)

    # 藤は作業なし、椿は管理者が編集済み（読めない要素が混じる）、赤松は独自に登録済み
    pine = add("kuromatsu")
    add("fuji", monthly_tasks=[], description="編集した解説")
    tsubaki = add(
        "tsubaki",
        monthly_tasks=[
            {"task_type": "watering", "description": "月が無い"},
            "壊れた要素",
            {"month": "4", "task_type": "custom_work", "description": "旬が無い"},
            {"month": 13, "description": "13 月"},
        ],
        viewing_seasons=[{"kind": "flower", "start_month": 3, "start_period": "初旬"}],
    )
    Species.objects.create(slug="my-red-pine", name="赤松")

    user = get_user_model().objects.create_user(email="old@example.com", password="pw12345!")
    plant = old_apps.get_model("bonsai", "BonsaiPlant").objects.create(
        user_id=user.pk, species_id=pine.pk, name="黒松一号"
    )
    month = pine.monthly_tasks[1]["month"]
    linked = f"species_task:{pine.pk}:{month}:1:{plant.pk}"
    # 月が合わない完了・もう無い品種の完了は、どの作業にも結び付かないので変えない
    kept = {
        f"species_task:{pine.pk}:{month % 12 + 1}:1:{plant.pk}",
        f"species_task:x:4:0:{plant.pk}",
    }
    for ref in {linked} | kept:
        old_apps.get_model("schedules", "CareScheduleCompletion").objects.create(
            user_id=user.pk, source_type="species_task", source_ref=ref, year_month=APRIL
        )

    migrate_to_latest()

    # 足りない品種だけが増え、編集済みの内容は変わらない。同じ名前の品種は二重に作らない
    added = {e["fields"]["slug"] for e in expansion["species"]}
    assert len(added) == 12
    slugs = set(BonsaiSpecies.objects.values_list("slug", flat=True))
    assert slugs == set(frozen) - {"akamatsu"} | {"my-red-pine"} | added
    assert BonsaiSpecies.objects.get(slug="fuji").description == "編集した解説"
    assert BonsaiSpecies.objects.get(slug="fuji").tasks.count() >= 5

    # 読めない要素は飛ばすが、番号は詰めない（完了の番号と対応するため）
    task = SpeciesTask.objects.get(species_id=tsubaki.pk, task_type="custom_work")
    assert (task.id, task.month, task.period) == (species_task_id(tsubaki.pk, 2), 4, None)
    assert not SpeciesViewingSeason.objects.filter(species_id=tsubaki.pk).exists()

    # 完了は、番号で指していた作業に付く
    refs = set(CareScheduleCompletion.objects.values_list("source_ref", flat=True))
    assert refs == kept | {f"species_task:{species_task_id(pine.pk, 1)}:{plant.pk}"}

    # 移行した行は、新しく作った DB の初期データと ID も内容も同じ（読み直しても増えない）
    shared = slugs - {"tsubaki", "my-red-pine"}
    migrated = rows(shared)
    call_command("loaddata", "bonsai_species_seed", verbosity=0)
    assert rows(shared) == migrated
    assert migrated[0]
    assert migrated[1]


def test_expansion_respects_admin_changes(db, expansion):
    """作業の追加と修正は、管理画面で編集・削除・追加した内容を変えない。"""
    migration = import_module("apps.bonsai.migrations.0007_expand_tasks")
    edited, deleted, plain = expansion["fixes"][:3]
    new_species = {e["pk"] for e in expansion["species"]}
    own, moved = [e for e in expansion["tasks"] if e["fields"]["species"] not in new_species][:2]

    # 追加前の状態を、初期データから巻き戻して作る
    call_command("loaddata", "bonsai_species_seed", verbosity=0)
    BonsaiSpecies.objects.filter(pk__in=new_species).delete()
    SpeciesTask.objects.filter(pk__in=[e["pk"] for e in expansion["tasks"]]).delete()
    SpeciesViewingSeason.objects.filter(pk__in=[e["pk"] for e in expansion["viewings"]]).delete()
    for fix in expansion["fixes"]:
        old = {("species_id" if k == "species" else k): v for k, v in fix["old"].items()}
        SpeciesTask.objects.filter(pk=fix["pk"]).update(**old)
    SpeciesTask.objects.filter(pk=edited["pk"]).update(description="管理者の文")
    SpeciesTask.objects.filter(pk=deleted["pk"]).delete()
    SpeciesTask.objects.create(
        species_id=own["fields"]["species"],
        month=own["fields"]["month"],
        task_type=own["fields"]["task_type"],
        description="管理者が足した作業",
    )

    for _ in range(2):  # もう一度動いても増えない
        migration.expand_tasks(django_apps, SimpleNamespace(connection=connection))

    assert SpeciesTask.objects.get(pk=edited["pk"]).description == "管理者の文"
    assert SpeciesTask.objects.get(pk=edited["pk"]).month == edited["old"]["month"]
    assert not SpeciesTask.objects.filter(pk=deleted["pk"]).exists()
    assert SpeciesTask.objects.get(pk=plain["pk"]).description == plain["new"]["description"]
    assert not SpeciesTask.objects.filter(pk=own["pk"]).exists()
    assert SpeciesTask.objects.filter(pk=moved["pk"]).exists()
    assert BonsaiSpecies.objects.count() == 42
    assert SpeciesTask.objects.count() == 416 - 1  # 削除した 1 件は戻らない
