"""デモデータ投入（``tools/demo_data.py``）のテスト。"""

from __future__ import annotations

import pytest
from django.core.management import call_command
from django.urls import reverse

from apps.bonsai.models import BonsaiMedia, BonsaiPlant
from apps.logs.models import CareLog
from apps.schedules.models import CareSchedule, CareScheduleCompletion
from apps.schedules.services import compose_viewing_calendar
from tools.demo_data import LOG_SPECS, PLANT_SPECS, SCHEDULE_SPECS, seed_demo_data


@pytest.fixture
def seeded(db, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    call_command("loaddata", "bonsai_species_seed", "monthly_advices_seed", verbosity=0)
    return seed_demo_data()


def test_seed_creates_a_full_demo_account(seeded):
    user, plants, _species = seeded
    assert [plant.name for plant in plants] == [spec[0] for spec in PLANT_SPECS]
    assert CareLog.objects.filter(user=user).count() == len(LOG_SPECS)
    assert CareSchedule.objects.filter(user=user).count() == len(SCHEDULE_SPECS)
    assert CareScheduleCompletion.objects.filter(user=user).exists()
    # 見ごろカレンダーに花・実・紅葉がそろう
    kinds = {bar.kind for row in compose_viewing_calendar(user) for bar in row.bars}
    assert kinds == {"flower", "fruit", "foliage"}
    # 複数種別のログと、薬剤付きの消毒ログがある
    assert CareLog.objects.filter(user=user, extra_tasks__isnull=False).exists()
    assert CareLog.objects.filter(user=user, pesticides__isnull=False).exists()


def test_seed_is_idempotent_and_leaves_other_users_alone(seeded, other_user):
    user, _plants, _species = seeded
    mine = BonsaiPlant.objects.create(user=other_user, name="黒松 太郎")
    before = (
        BonsaiPlant.objects.filter(user=user).count(),
        CareLog.objects.count(),
        CareSchedule.objects.count(),
        BonsaiMedia.objects.count(),
        CareScheduleCompletion.objects.count(),
    )

    seed_demo_data()

    assert before == (
        BonsaiPlant.objects.filter(user=user).count(),
        CareLog.objects.count(),
        CareSchedule.objects.count(),
        BonsaiMedia.objects.count(),
        CareScheduleCompletion.objects.count(),
    )
    mine.refresh_from_db()
    assert mine.user == other_user


def test_seeded_screens_render(client, seeded):
    user, plants, _species = seeded
    client.force_login(user)
    paths = [
        reverse("bonsai:home"),
        reverse("schedules:list"),
        reverse("schedules:year"),
        reverse("schedules:viewing"),
        reverse("schedules:review"),
        reverse("logs:list"),
        *(reverse("bonsai:detail", kwargs={"pk": plant.pk}) for plant in plants),
    ]
    for path in paths:
        assert client.get(path).status_code == 200, path
