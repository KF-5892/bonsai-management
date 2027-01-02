"""品種の初期データと、作業を 1 件ずつ編集したときの完了の扱いのテスト。"""

from __future__ import annotations

from datetime import date

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command

from apps.bonsai.models import BonsaiPlant, BonsaiSpecies, SpeciesTask
from apps.bonsai.tests.factories import create_species
from apps.schedules.models import CompletionSourceType
from apps.schedules.services import compose_monthly_todos, mark_todo_done

APRIL = date(2026, 4, 1)


@pytest.fixture
def seeded(db):
    call_command("loaddata", "bonsai_species_seed", verbosity=0)


def test_every_seed_species_is_complete(seeded):
    assert BonsaiSpecies.objects.count() == 42
    for species in BonsaiSpecies.objects.prefetch_related("tasks", "viewings"):
        assert species.description
        assert species.tasks.count() >= 5, species.name
        for task in species.tasks.all():
            task.full_clean()
            assert task.period
            assert task.description.endswith("。")
        # 同じ月に同じ種別の作業が並ばない
        assert len({(t.month, t.task_type) for t in species.tasks.all()}) == species.tasks.count()
        for viewing in species.viewings.all():
            viewing.full_clean()


@pytest.fixture
def pine(db):
    """4 月に作業が 3 件ある品種と、それを持つ利用者の鉢。"""
    user = get_user_model().objects.create_user(email="pine@example.com", password="pw12345!")
    species = create_species(
        slug="pine",
        name="松",
        tasks=[
            {"month": 4, "period": "上旬", "task_type": "watering", "description": "一"},
            {"month": 4, "period": "中旬", "task_type": "pruning", "description": "二"},
            {"month": 4, "period": "下旬", "task_type": "fertilizing", "description": "三"},
        ],
    )
    return BonsaiPlant.objects.create(user=user, species=species, name="松一号")


def done(plant):
    return [t.description for t in compose_monthly_todos(plant.user, APRIL) if t.is_done]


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
