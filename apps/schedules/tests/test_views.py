"""schedules アプリのビュー最小スモークテスト。"""

from __future__ import annotations

from django.urls import reverse


def test_schedules_list_requires_login(client):
    res = client.get(reverse("schedules:list"))
    assert res.status_code == 302


def test_schedules_list_renders(client, user):
    client.force_login(user)
    res = client.get(reverse("schedules:list"))
    assert res.status_code == 200
    assert "todos" in res.context


def test_todo_complete_redirects_to_log_create(client, user):
    client.force_login(user)
    res = client.post(
        reverse(
            "schedules:todo_complete",
            kwargs={"source_type": "advice", "source_ref": "advice:abc-123"},
        ),
        data={"year": 2026, "month": 5, "task_type": "watering"},
    )
    assert res.status_code == 302
    assert reverse("logs:create") in res.url
    assert "source_type=advice" in res.url
    assert "year_month=2026-05" in res.url


# ---------------------------------------------------------------------------
# 表示方法の切替（盆栽ごと / 作業ごと）
# ---------------------------------------------------------------------------
def _make_plants(user):
    """5 月に芽摘み・施肥がある松 2 鉢と、施肥だけのもみじ 1 鉢を作る。"""
    from apps.bonsai.models import BonsaiPlant, BonsaiSpecies

    pine = BonsaiSpecies.objects.create(
        slug="view-pine",
        name="黒松",
        monthly_tasks=[
            {"month": 5, "period": "中旬", "task_type": "bud_pinching", "description": "芽を摘む"},
            {"month": 5, "period": "上旬", "task_type": "fertilizing", "description": "置き肥"},
        ],
    )
    maple = BonsaiSpecies.objects.create(
        slug="view-maple",
        name="もみじ",
        monthly_tasks=[
            {"month": 5, "period": "下旬", "task_type": "fertilizing", "description": "薄い液肥"},
        ],
    )
    BonsaiPlant.objects.create(user=user, name="松A", species=pine)
    BonsaiPlant.objects.create(user=user, name="松B", species=pine)
    BonsaiPlant.objects.create(user=user, name="もみじC", species=maple)


def test_schedules_list_groups_by_bonsai_by_default(client, user):
    _make_plants(user)
    client.force_login(user)
    res = client.get(reverse("schedules:list"), {"year": 2026, "month": 5})

    assert res.context["group_mode"] == "bonsai"
    groups = [g for g in res.context["groups"] if g.bonsai_id]
    assert [g.label for g in groups] == ["もみじC", "松A", "松B"]
    # グループ内は時期の早い順（上旬の施肥 → 中旬の芽摘み）
    pine_a = groups[1]
    assert [t.task_type for t in pine_a.todos] == ["fertilizing", "bud_pinching"]


def test_schedules_list_groups_by_task(client, user):
    _make_plants(user)
    client.force_login(user)
    res = client.get(reverse("schedules:list"), {"year": 2026, "month": 5, "view": "task"})

    assert res.context["group_mode"] == "task"
    groups = {g.label: g for g in res.context["groups"]}
    assert [t.bonsai_name for t in groups["施肥"].todos] == ["もみじC", "松A", "松B"]
    assert [t.bonsai_name for t in groups["芽摘み"].todos] == ["松A", "松B"]
    # TaskType の定義順（施肥 → 芽摘み）で並ぶ
    labels = [g.label for g in res.context["groups"]]
    assert labels.index("施肥") < labels.index("芽摘み")


def test_schedules_list_remembers_group_mode(client, user):
    client.force_login(user)
    client.get(reverse("schedules:list"), {"view": "task"})
    assert client.get(reverse("schedules:list")).context["group_mode"] == "task"
    # 不正な値は無視して前回の選択を保つ
    assert client.get(reverse("schedules:list"), {"view": "x"}).context["group_mode"] == "task"
    client.get(reverse("schedules:list"), {"view": "bonsai"})
    assert client.get(reverse("schedules:list")).context["group_mode"] == "bonsai"


def test_group_todos_puts_done_last_and_common_group_last(user):
    from datetime import date

    from apps.schedules.models import MonthlyAdvice
    from apps.schedules.services import compose_monthly_todos, group_todos, mark_todo_done

    _make_plants(user)
    MonthlyAdvice.objects.create(
        month=5,
        title="水切れ注意",
        advice_text="朝夕に確認",
        category="watering",
        is_published=True,
    )
    ym = date(2026, 5, 1)
    todos = compose_monthly_todos(user, ym)
    first = next(t for t in todos if t.bonsai_name == "もみじC")
    mark_todo_done(user, first.source_type, first.source_ref, ym)
    todos = compose_monthly_todos(user, ym)

    by_bonsai = group_todos(todos, "bonsai")
    assert by_bonsai[-1].label == "全体"
    assert by_bonsai[-1].bonsai_id is None

    fertilizing = next(g for g in group_todos(todos, "task") if g.label == "施肥")
    assert fertilizing.todos[-1].bonsai_name == "もみじC"
    assert fertilizing.pending == 2
    assert fertilizing.total == 3
