"""品種の読み・別名を使う検索と、盆栽フォームの品種の並びのテスト。"""

from __future__ import annotations

from datetime import datetime

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from apps.bonsai.forms import BonsaiPlantForm
from apps.bonsai.models import BonsaiPlant, BonsaiSpecies, Tag
from apps.bonsai.readings import READINGS, contains, find_species, group_by_category, species_q
from apps.bonsai.tests.factories import create_species
from apps.logs.models import CareLog, CareLogExtraTask

NOON = timezone.make_aware(datetime(2026, 4, 10, 12))


@pytest.fixture
def seeded(db):
    call_command("loaddata", "bonsai_species_seed", verbosity=0)


@pytest.fixture
def plant(user):
    species = create_species(
        slug="kuromatsu",
        name="黒松",
        scientific_name="Pinus thunbergii",
        category="conifer",
        tasks=[{"month": 7, "task_type": "pruning", "description": "芽切りをする。"}],
    )
    return BonsaiPlant.objects.create(user=user, species=species, name="一号")


def names(query: str) -> set[str]:
    return set(BonsaiSpecies.objects.filter(species_q(query)).values_list("name", flat=True))


def test_every_seed_species_has_a_reading(seeded):
    for species in BonsaiSpecies.objects.all():
        assert species.slug in READINGS, species.name
        # 読みでも名前でも、ちょうどその品種が 1 つに決まる
        assert find_species(READINGS[species.slug][0]) == (species, [])
        assert find_species(species.name) == (species, [])


def test_short_readings_do_not_mix_species(seeded):
    assert names("くろまつ") == names("クロマツ") == {"黒松"}
    assert names("もみじ") == {"楓"}
    assert names("ふじ") == {"藤"}
    assert names("かえで") == {"楓", "唐楓"}
    assert {"梅", "ウメモドキ"} <= names("うめ")
    assert "黒松" not in names("うめ")
    assert names("き") == set()
    assert not contains("うめ", " ")


def search(client, user, query):
    client.force_login(user)
    return client.get(reverse("search"), {"q": query}).context


@pytest.mark.parametrize("query", ["黒松", "くろまつ", "クロマツ"])
def test_search_by_species_name_and_reading(client, user, plant, query):
    CareLog.objects.create(user=user, bonsai=plant, task_type="watering", performed_at=NOON)
    found = search(client, user, query)
    assert found["plants"] == [plant]
    assert len(found["logs"]) == 1
    assert found["species_list"] == [plant.species]

    # ホームの「マイ盆栽」も同じ
    BonsaiPlant.objects.create(user=user, name="品種なし")
    assert client.get(reverse("bonsai:home"), {"q": query}).context["plants"] == [plant]


def test_search_logs_by_task_label_without_duplicates(client, user, other_user, plant):
    log = CareLog.objects.create(
        user=user, bonsai=plant, task_type="leaf_misting", performed_at=NOON
    )
    for task_type in ("bud_pinching", "defoliation"):
        CareLogExtraTask.objects.create(log=log, task_type=task_type)
    CareLog.objects.create(user=user, bonsai=plant, task_type="watering", performed_at=NOON)
    others = BonsaiPlant.objects.create(user=other_user, name="他人")
    CareLog.objects.create(
        user=other_user, bonsai=others, task_type="bud_pinching", performed_at=NOON
    )
    assert search(client, user, "芽摘み")["logs"] == [log]
    assert search(client, user, "葉")["logs"] == [log]  # 葉水と葉刈りの両方に当たる


def test_search_species_by_scientific_name_and_task(client, user, plant):
    assert search(client, user, "thunbergii")["species_list"] == [plant.species]
    other = create_species(
        slug="a",
        name="あ",
        tasks=[{"month": m, "task_type": "other", "description": "黒松と同じ。"} for m in (1, 2)],
    )
    # 名前に当たる品種を先に、説明だけに当たる品種を後に、1 回ずつ出す
    assert search(client, user, "黒松")["species_list"] == [plant.species, other]


def test_search_query_count(client, user, plant, django_assert_max_num_queries):
    """盆栽・ログ・追加の作業・記事・品種の 5 回に、ログイン（とその他の共通処理）を加えた数。"""
    for _ in range(3):
        CareLog.objects.create(user=user, bonsai=plant, task_type="watering", performed_at=NOON)
    client.force_login(user)
    with django_assert_max_num_queries(8):
        client.get(reverse("search"), {"q": "くろまつ"})


def test_species_choices_are_grouped_in_reading_order(seeded, user):
    groups = dict(group_by_category(BonsaiSpecies.objects.all()))
    assert list(groups) == ["針葉樹", "広葉樹", "花物", "実物"]
    order = [item.name for item in groups["針葉樹"]]
    assert [name for name in order if name in {"黒松", "五葉松", "赤松", "蝦夷松"}] == [
        "赤松",
        "蝦夷松",
        "黒松",
        "五葉松",
    ]

    html = str(BonsaiPlantForm(user=user)["species"])
    assert html.count("<optgroup") == 4
    assert html.count("<option") == BonsaiSpecies.objects.count() + 1
    assert '<option value="" selected>選択してください</option>' in html


def test_plant_form_keeps_species(client, user, plant):
    form = BonsaiPlantForm(instance=plant, user=user)
    assert f'<option value="{plant.species_id}" selected>黒松</option>' in str(form["species"])

    client.force_login(user)
    url = reverse("bonsai:edit", kwargs={"pk": plant.pk})
    data = {"name": "一号", "health_status": "good"}
    client.post(url, {**data, "species": plant.species_id})
    plant.refresh_from_db()
    assert plant.species is not None
    client.post(url, {**data, "species": ""})
    plant.refresh_from_db()
    assert plant.species is None


def test_plant_form_guides_to_tags_only_when_empty(client, user):
    client.force_login(user)
    url = reverse("bonsai:create")
    link = f'<a href="{reverse("bonsai:tag_list")}" class="link">タグ管理</a>'
    assert link in client.get(url).content.decode()
    Tag.objects.create(user=user, name="棚 1")
    assert link not in client.get(url).content.decode()
