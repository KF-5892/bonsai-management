"""品種の初期データと、稼働中の DB へ届けるマイグレーションのテスト。"""

from __future__ import annotations

import json
from datetime import date
from importlib import import_module
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection

from apps.bonsai.models import BonsaiPlant, BonsaiSpecies, SpeciesTask, SpeciesViewingSeason
from apps.bonsai.species_ids import species_task_id
from apps.schedules.models import CareScheduleCompletion, CompletionSourceType
from apps.schedules.services import compose_monthly_todos, mark_todo_done

expand = import_module("apps.bonsai.migrations.0003_expand_species")
copy = import_module("apps.bonsai.migrations.0005_copy_species_tasks")
relink = import_module("apps.schedules.migrations.0004_completion_by_task_id")
FROZEN = {
    e["fields"]["slug"]: e["fields"] for e in json.loads(expand.SEED.read_text(encoding="utf-8"))
}
APRIL = date(2026, 4, 1)


@pytest.fixture
def seeded(db):
    call_command("loaddata", "bonsai_species_seed", verbosity=0)


def snapshot():
    return (
        list(SpeciesTask.objects.order_by("id").values()),
        list(SpeciesViewingSeason.objects.order_by("id").values()),
    )


def test_every_seed_species_is_complete(seeded):
    assert BonsaiSpecies.objects.count() == 30
    for species in BonsaiSpecies.objects.prefetch_related("tasks"):
        assert species.description
        assert species.tasks.count() >= 5, species.name
        for task in species.tasks.all():
            task.full_clean()
            assert task.period
            assert task.description.endswith("。")


def test_expand_leaves_a_new_database_to_the_seed(db):
    expand.expand_species(apps, SimpleNamespace(connection=connection))
    assert not BonsaiSpecies.objects.exists()


def test_expand_adds_only_what_is_missing(seeded):
    # 追加前の状態を再現する。藤は作業なし、椿は管理者が作業を登録済み、赤松は独自に登録済み
    BonsaiSpecies.objects.exclude(slug__in=["kuromatsu", "fuji", "tsubaki"]).delete()
    BonsaiSpecies.objects.filter(slug="fuji").update(monthly_tasks=[], description="編集した解説")
    edited = [{"month": 5, "period": "上旬", "task_type": "other", "description": "独自の作業。"}]
    BonsaiSpecies.objects.filter(slug="tsubaki").update(monthly_tasks=edited)
    BonsaiSpecies.objects.create(slug="my-red-pine", name="赤松")

    for _ in range(2):  # 2 回動いても変わらない
        expand.expand_species(apps, SimpleNamespace(connection=connection))

    by_slug = {s.slug: s for s in BonsaiSpecies.objects.all()}
    assert by_slug["fuji"].monthly_tasks == FROZEN["fuji"]["monthly_tasks"]
    assert by_slug["fuji"].description == "編集した解説"
    assert by_slug["tsubaki"].monthly_tasks == edited
    assert "akamatsu" not in by_slug  # 同じ名前の品種を二重に作らない
    assert set(by_slug) == set(FROZEN) - {"akamatsu"} | {"my-red-pine"}


def test_copy_gives_the_same_rows_as_the_seed(seeded):
    """JSON から移した DB と、新しく作った DB で、行の ID も内容も同じになる。"""
    expected = snapshot()
    SpeciesTask.objects.all().delete()
    SpeciesViewingSeason.objects.all().delete()
    for slug, fields in FROZEN.items():
        BonsaiSpecies.objects.filter(slug=slug).update(
            monthly_tasks=fields["monthly_tasks"], viewing_seasons=fields["viewing_seasons"]
        )

    copy.copy_species_tasks(apps, None)
    assert snapshot() == expected
    copy.copy_species_tasks(apps, None)
    assert snapshot() == expected


def test_copy_skips_unreadable_entries_without_renumbering(db):
    species = BonsaiSpecies.objects.create(
        slug="x",
        name="X",
        monthly_tasks=[
            {"task_type": "watering", "description": "月が無い"},
            "壊れた要素",
            {"month": "4", "task_type": "custom_work", "description": "旬が無い"},
            {"month": 13, "description": "13 月"},
        ],
        viewing_seasons=[{"kind": "flower", "start_month": 3, "start_period": "初旬"}],
    )
    copy.copy_species_tasks(apps, None)

    task = SpeciesTask.objects.get()
    assert (task.id, task.month, task.period) == (species_task_id(species.id, 2), 4, None)
    assert task.task_type == "custom_work"
    assert not SpeciesViewingSeason.objects.exists()


@pytest.fixture
def pine(db):
    """作業を JSON から移した品種と、それを持つ利用者の鉢。"""
    user = get_user_model().objects.create_user(email="pine@example.com", password="pw12345!")
    species = BonsaiSpecies.objects.create(
        slug="pine",
        name="松",
        monthly_tasks=[
            {"month": 4, "period": "上旬", "task_type": "watering", "description": "一"},
            {"month": 4, "period": "中旬", "task_type": "pruning", "description": "二"},
            {"month": 4, "period": "下旬", "task_type": "fertilizing", "description": "三"},
        ],
    )
    copy.copy_species_tasks(apps, None)
    return BonsaiPlant.objects.create(user=user, species=species, name="松一号")


def done(plant):
    return [t.description for t in compose_monthly_todos(plant.user, APRIL) if t.is_done]


def test_completions_follow_their_task(pine):
    old_ref = f"species_task:{pine.species_id}:4:1:{pine.id}"
    CareScheduleCompletion.objects.create(
        user=pine.user, source_type="species_task", source_ref=old_ref, year_month=APRIL
    )
    # 月が合わない完了・もう無い作業の完了・作業以外の完了は変えない
    kept = {f"species_task:{pine.species_id}:5:1:{pine.id}", f"species_task:gone:4:0:{pine.id}"}
    for ref in kept:
        CareScheduleCompletion.objects.create(
            user=pine.user, source_type="species_task", source_ref=ref, year_month=APRIL
        )
    assert done(pine) == []

    relink.link_by_task_id(apps, None)
    relink.link_by_task_id(apps, None)
    assert done(pine) == ["二"]
    refs = set(CareScheduleCompletion.objects.values_list("source_ref", flat=True))
    assert kept < refs
    assert len(refs) == 3

    relink.link_by_index(apps, None)
    refs = set(CareScheduleCompletion.objects.values_list("source_ref", flat=True))
    assert refs == kept | {old_ref}


def test_editing_tasks_does_not_move_completions(pine):
    """前の作業を消したり、間に足したりしても、完了は元の作業に付いたまま。"""
    second = next(t for t in compose_monthly_todos(pine.user, APRIL) if t.description == "二")
    mark_todo_done(pine.user, second.source_type, second.source_ref, APRIL)

    pine.species.tasks.get(description="一").delete()
    pine.species.tasks.create(month=4, period=1, task_type="other", description="新しい作業")
    pine.species.tasks.filter(description="二").update(period=3)
    assert done(pine) == ["二"]


@pytest.mark.parametrize("with_plant", [True, False])
def test_reference_from_an_old_page_is_understood(pine, with_plant):
    """更新前から開いていた画面から届く、番号で指した完了も、正しい作業に付く。"""
    ref = f"species_task:{pine.species_id}:4:1" + (f":{pine.id}" if with_plant else "")
    mark_todo_done(
        pine.user,
        CompletionSourceType.SPECIES_TASK,
        ref,
        APRIL,
        bonsai=None if with_plant else pine,
    )
    assert done(pine) == ["二"]


def test_admin_edits_tasks_as_rows(admin_client, pine):
    url = f"/admin/bonsai/bonsaispecies/{pine.species_id}/change/"
    html = admin_client.get(url).content.decode()
    assert 'name="tasks-0-month"' in html
    assert "viewings-__prefix__-start_period" in html
    assert 'name="monthly_tasks"' not in html

    def post(month):
        data = {"slug": "pine", "name": "松", "category": "other", "description": ""}
        for prefix, total in (("tasks", 1), ("viewings", 0)):
            data |= {f"{prefix}-TOTAL_FORMS": total, f"{prefix}-INITIAL_FORMS": 0}
        data |= {"tasks-0-month": month, "tasks-0-period": "", "tasks-0-task_type": "watering"}
        return admin_client.post(url, data | {"tasks-0-description": "追加"})

    assert post(13).status_code == 200  # 誤った月は保存できない
    assert not SpeciesTask.objects.filter(description="追加").exists()
    assert post(6).status_code == 302
    assert SpeciesTask.objects.get(description="追加").month == 6
