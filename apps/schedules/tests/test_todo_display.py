"""やることの並び順・助言の表示・「記録する」の引き継ぎ・ログイン切れのテスト。"""

from __future__ import annotations

from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from apps.bonsai.models import BonsaiPlant
from apps.bonsai.tests.factories import create_species
from apps.schedules.models import CareScheduleCompletion, MonthlyAdvice
from apps.schedules.services import compose_monthly_todos

MAY = date(2026, 5, 1)


def _advice(title="梅雨前の風通し", category="病害虫"):
    return MonthlyAdvice.objects.create(
        month=5, title=title, advice_text="棚の間隔を空ける。", category=category
    )


def test_monthly_todos_are_ordered_by_period(user):
    species = create_species(
        slug="order",
        name="ボケ",
        tasks=[
            {"month": 5, "period": "下旬", "task_type": "fertilizing", "description": "置き肥"},
            {"month": 5, "period": "中旬", "task_type": "pruning", "description": "切り戻す"},
        ],
    )
    for name in ("鉢A", "鉢B"):
        BonsaiPlant.objects.create(user=user, species=species, name=name)
    _advice()
    # 中旬が下旬より先、同じ月末までなら助言より鉢の作業が先
    assert [(t.bonsai_name, t.task_type) for t in compose_monthly_todos(user, MAY)] == [
        ("鉢A", "pruning"),
        ("鉢B", "pruning"),
        ("鉢A", "fertilizing"),
        ("鉢B", "fertilizing"),
        (None, "病害虫"),
    ]


@pytest.mark.parametrize("view", ["bonsai", "task"])
def test_advice_title_is_shown_in_the_list(client, user, view):
    _advice()
    client.force_login(user)
    res = client.get(reverse("schedules:list"), {"year": 2026, "month": 5, "view": view})
    html = res.content.decode()
    assert "棚の間隔を空ける。" in html
    assert 'aria-label="梅雨前の風通しのステータス"' in html
    # 読み上げ名と通知用の名前（data-name）のほかに、見出しとしても出る
    assert html.count("梅雨前の風通し") == 3


def test_advice_title_is_shown_in_the_bulk_screen(client, user):
    _advice()
    client.force_login(user)
    res = client.get(reverse("schedules:todo_bulk_status"), {"year": 2026, "month": 5})
    assert "梅雨前の風通し：棚の間隔を空ける。" in res.content.decode()


@pytest.mark.parametrize(
    ("category", "task_type"),
    [
        ("灌水", "watering"),
        ("潅水", "watering"),
        ("植え替え", "repotting"),
        ("施肥", "fertilizing"),
        ("病害虫", "病害虫"),
        ("", "other"),
    ],
)
def test_advice_category_becomes_a_task_type(user, category, task_type):
    _advice(category=category)
    assert compose_monthly_todos(user, MAY)[0].task_type == task_type


def _complete(client, **data):
    res = client.post(
        reverse("schedules:todo_complete", args=["advice", "advice:abc"]),
        {"year": 2026, "month": 5, **data},
    )
    parts = urlsplit(res.url)
    assert parts.path == reverse("logs:create")
    return parse_qs(parts.query)


def test_complete_passes_only_known_task_types(client, user):
    client.force_login(user)
    assert "task_type" not in _complete(client, task_type="防寒")
    assert _complete(client, task_type="watering")["task_type"] == ["watering"]


def test_complete_passes_next_to_the_log_form(client, user):
    client.force_login(user)
    back = "/schedules/?year=2026&month=5&status=done"
    params = _complete(client, next=back)
    assert params["next"] == [back]
    assert params["source_ref"] == ["advice:abc"]
    assert params["year_month"] == ["2026-05"]
    assert "next" not in _complete(client, next="https://example.com/")


@pytest.mark.parametrize("name", ["schedules:list", "schedules:review"])
def test_record_form_sends_the_current_screen_as_next(client, user, name):
    _advice()
    client.force_login(user)
    html = client.get(reverse(name), {"year": 2026, "month": 5}).content.decode()
    form = html.split("/complete/", 1)[1].split("</form>", 1)[0]
    assert f'name="next" value="{reverse(name)}?year=2026&amp;month=5"' in form


# ---------------------------------------------------------------------------
# ログインが切れた状態での操作
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["schedules:todo_status", "schedules:todo_complete"])
@pytest.mark.parametrize(
    ("next_url", "expected"),
    [
        ("/schedules/?year=2026&month=5", "/schedules/?year=2026&month=5"),
        ("https://example.com/", "/"),
        ("", "/"),
    ],
)
def test_expired_login_returns_to_the_screen_after_login(client, user, name, next_url, expected):
    res = client.post(
        reverse(name, args=["advice", "advice:abc"]), {"status": "done", "next": next_url}
    )
    assert parse_qs(urlsplit(res.url).query)["next"] == [expected]
    assert "もう一度操作してください" in client.get(res.url).content.decode()

    res = client.post(res.url, {"login": user.email, "password": "testpass1234"}, follow=True)
    assert res.status_code == 200
    assert res.redirect_chain[-1][0] == expected
    assert not CareScheduleCompletion.objects.exists()
