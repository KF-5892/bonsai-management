"""繰り返し予定の展開と、回ごとの完了状態のテスト。"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.assistant.services.tools import Toolbox
from apps.bonsai.models import BonsaiPlant
from apps.logs.models import CareLog
from apps.schedules.forms import CareScheduleForm
from apps.schedules.models import CareSchedule, CareScheduleCompletion, RepeatType
from apps.schedules.services import (
    compose_monthly_todos,
    compose_todos_for_range,
    compose_yearly_summaries,
    mark_todo_done,
    next_schedule_date,
    set_todo_status,
    summarize_monthly_todos,
)

APRIL = date(2026, 4, 1)


@pytest.fixture
def plant(user):
    return BonsaiPlant.objects.create(user=user, name="太郎")


@pytest.fixture
def make(user, plant):
    """予定を作る。登録日は既定で起点より前にし、実行日に左右されないようにする。"""

    def _make(repeat_type, start, *, created=date(2020, 1, 1), **extra):
        sched = CareSchedule.objects.create(
            user=user,
            bonsai=plant,
            task_type="watering",
            title="水やり",
            repeat_type=repeat_type,
            start_date=start,
            **extra,
        )
        CareSchedule.objects.filter(pk=sched.pk).update(
            created_at=timezone.make_aware(datetime(created.year, created.month, created.day, 9))
        )
        return sched

    return _make


def _dates(user, year, month):
    return [t.period_start for t in compose_monthly_todos(user, date(year, month, 1))]


def _today(monkeypatch, today):
    original = timezone.localdate
    monkeypatch.setattr(
        timezone, "localdate", lambda value=None, *args: original(value, *args) if value else today
    )


# ---------------------------------------------------------------------------
# 展開
# ---------------------------------------------------------------------------
def test_weekly_repeats_on_the_same_weekday(user, make):
    sched = make(RepeatType.WEEKLY, date(2026, 4, 8))

    assert _dates(user, 2026, 3) == []
    todos = compose_monthly_todos(user, APRIL)
    assert [t.period for t in todos] == ["8日", "15日", "22日", "29日"]
    # 起点の回だけは、これまでの完了記録と同じキー
    assert [t.source_ref for t in todos[:2]] == [
        f"schedule:{sched.id}",
        f"schedule:{sched.id}:2026-04-15",
    ]
    assert _dates(user, 2026, 5) == [date(2026, 5, day) for day in (6, 13, 20, 27)]
    # 年をまたいでも曜日がずれない
    assert all(d.weekday() == 2 for d in _dates(user, 2027, 1))


def test_monthly_is_clamped_to_the_last_day(user, make):
    sched = make(RepeatType.MONTHLY, date(2027, 10, 31))

    assert _dates(user, 2027, 11) == [date(2027, 11, 30)]
    assert _dates(user, 2028, 1) == [date(2028, 1, 31)]
    assert _dates(user, 2028, 2) == [date(2028, 2, 29)]
    assert _dates(user, 2029, 2) == [date(2029, 2, 28)]
    todo = compose_monthly_todos(user, date(2028, 2, 1))[0]
    assert todo.source_ref == f"schedule:{sched.id}"


def test_yearly_on_leap_day_falls_back_to_february_28(user, make):
    make(RepeatType.YEARLY, date(2024, 2, 29))

    assert _dates(user, 2024, 2) == [date(2024, 2, 29)]
    assert _dates(user, 2025, 2) == [date(2025, 2, 28)]
    assert _dates(user, 2028, 2) == [date(2028, 2, 29)]
    assert _dates(user, 2025, 3) == []


def test_daily_is_one_todo_per_month(user, make):
    make(RepeatType.DAILY, date(2026, 4, 10))

    april, may = (compose_monthly_todos(user, date(2026, m, 1)) for m in (4, 5))
    assert [(t.period_start, t.period_end, t.period) for t in april + may] == [
        (date(2026, 4, 10), date(2026, 4, 30), "毎日"),
        (date(2026, 5, 1), date(2026, 5, 31), "毎日"),
    ]


def test_next_run_at_is_the_origin(user, make):
    make(RepeatType.WEEKLY, date(2026, 4, 1), next_run_at=date(2026, 4, 21))
    assert _dates(user, 2026, 4) == [date(2026, 4, 21), date(2026, 4, 28)]


@pytest.mark.parametrize("repeat_type", [RepeatType.NONE, RepeatType.CUSTOM])
def test_non_repeating_schedules_appear_once(user, make, repeat_type):
    make(repeat_type, date(2026, 4, 1))
    assert _dates(user, 2026, 4) == [APRIL]
    assert compose_monthly_todos(user, APRIL)[0].period is None
    assert _dates(user, 2026, 5) == []


def test_inactive_schedule_is_not_expanded(user, make):
    make(RepeatType.WEEKLY, date(2026, 4, 1), is_active=False)
    assert _dates(user, 2026, 4) == _dates(user, 2026, 5) == []


@pytest.mark.parametrize(
    ("repeat_type", "june"),
    [
        (RepeatType.WEEKLY, [date(2026, 6, 17), date(2026, 6, 24)]),
        (RepeatType.DAILY, [date(2026, 6, 15)]),
        (RepeatType.MONTHLY, []),
    ],
)
def test_past_months_before_registration_are_not_filled(user, make, repeat_type, june):
    """過去の日付で登録しても、登録前の月にやり残しを並べない（起点の回は出す）。"""
    make(repeat_type, date(2026, 4, 1), created=date(2026, 6, 15))
    assert _dates(user, 2026, 4) == [APRIL]
    assert _dates(user, 2026, 5) == []
    assert _dates(user, 2026, 6) == june
    assert _dates(user, 2026, 7)


# ---------------------------------------------------------------------------
# 完了状態
# ---------------------------------------------------------------------------
def test_old_completion_stays_on_the_first_occurrence(user, make):
    sched = make(RepeatType.WEEKLY, date(2026, 4, 1))
    mark_todo_done(user, "schedule", f"schedule:{sched.id}", APRIL)

    done = [t.period_start for t in compose_monthly_todos(user, APRIL) if t.is_done]
    assert done == [APRIL]


def test_each_week_is_completed_separately(user, plant, make):
    make(RepeatType.WEEKLY, date(2026, 4, 1))
    second = compose_monthly_todos(user, APRIL)[1]
    completion = mark_todo_done(user, second.source_type, second.source_ref, APRIL)
    # 日付付きのキーからも対象の鉢を補う
    assert completion.bonsai == plant

    summary = summarize_monthly_todos(user, APRIL)
    assert (summary.done, summary.total) == (1, 5)
    assert [t.period_start for t in summary.todos if t.is_done] == [date(2026, 4, 8)]


def test_monthly_completion_does_not_leak_into_the_next_month(user, make):
    make(RepeatType.MONTHLY, date(2026, 4, 15))
    todo = compose_monthly_todos(user, APRIL)[0]
    set_todo_status(user, todo.source_type, todo.source_ref, todo.completion_month, "done")
    assert compose_monthly_todos(user, APRIL)[0].is_done
    assert not compose_monthly_todos(user, date(2026, 5, 1))[0].is_done


def test_week_across_months_keeps_the_month_of_each_occurrence(user, make):
    """4/27〜5/3 の週: 木曜の回は 4 月、金曜の回は 5 月に記録される。"""
    make(RepeatType.WEEKLY, date(2026, 4, 2))
    make(RepeatType.WEEKLY, date(2026, 4, 3))
    todos = compose_todos_for_range(user, date(2026, 4, 27), date(2026, 5, 3))
    assert [(t.period_start, t.completion_month) for t in todos] == [
        (date(2026, 4, 30), APRIL),
        (date(2026, 5, 1), date(2026, 5, 1)),
    ]
    for todo in todos:
        set_todo_status(user, todo.source_type, todo.source_ref, todo.completion_month, "done")
    todos = compose_todos_for_range(user, date(2026, 4, 27), date(2026, 5, 3))
    assert all(t.is_done for t in todos)


def test_yearly_summaries_expand_without_extra_queries(user, make, django_assert_num_queries):
    make(RepeatType.WEEKLY, date(2026, 1, 1))
    make(RepeatType.MONTHLY, date(2026, 1, 31))
    with django_assert_num_queries(4):
        summaries = compose_yearly_summaries(user, 2026)
    # 木曜の回数 + 毎月 1 回
    assert [s.total for s in summaries] == [6, 5, 5, 6, 5, 5, 6, 5, 5, 6, 5, 6]


# ---------------------------------------------------------------------------
# 画面との往復
# ---------------------------------------------------------------------------
def test_status_and_log_roundtrip_from_the_list(client, user, make):
    """一覧のフォームが送る値で、選んだ回だけが変わる。"""
    make(RepeatType.WEEKLY, date(2026, 4, 1))
    client.force_login(user)
    page = {"year": 2026, "month": 4, "status": ["pending", "in_progress", "done"]}
    res = client.get(reverse("schedules:list"), page)
    second, third = res.context["todos"][1:3]
    html = res.content.decode()

    status_url = reverse("schedules:todo_status", args=[second.source_type, second.source_ref])
    complete_url = reverse("schedules:todo_complete", args=[third.source_type, third.source_ref])
    assert f'action="{status_url}"' in html and f'action="{complete_url}"' in html
    # 同じ鉢・同じ作業の別の回を、読み上げでも区別できる
    assert 'aria-label="太郎の潅水（8日）のステータス"' in html

    client.post(status_url, {"year": 2026, "month": 4, "status": "done"})
    res = client.post(complete_url, {"year": 2026, "month": 4, "task_type": "watering"})
    form = client.get(res.url)
    assert form.context["source_ref"] == third.source_ref
    client.post(
        res.url,
        {
            "bonsai": third.bonsai_id,
            "task_type": ["watering"],
            "performed_at": "2026-04-15T08:00",
        },
    )
    assert CareLog.objects.count() == 1

    todos = client.get(reverse("schedules:list"), page).context["todos"]
    done = [t.period_start for t in todos if t.is_done]
    assert done == [date(2026, 4, 8), date(2026, 4, 15)]


def test_home_week_view_roundtrip_across_months(client, user, make, monkeypatch):
    """4/29（水）の週表示から、5/1 の回を完了にする。"""
    _today(monkeypatch, date(2026, 4, 29))
    make(RepeatType.WEEKLY, date(2026, 4, 3))
    client.force_login(user)
    url = reverse("bonsai:home") + "?range=week"
    res = client.get(url)
    (todo,) = res.context["todos"]
    assert todo.period_start == date(2026, 5, 1)
    # フォームは、表示中の 4 月ではなく、その回の月を送る
    assert '<input type="hidden" name="month" value="5">' in res.content.decode()

    client.post(
        reverse("schedules:todo_status", args=[todo.source_type, todo.source_ref]),
        {"year": 2026, "month": 5, "status": "done"},
    )
    assert client.get(url).context["todo_done"] == 1
    assert compose_monthly_todos(user, date(2026, 5, 1))[-1].is_done


def test_bulk_status_changes_only_the_selected_occurrences(client, user, make):
    make(RepeatType.WEEKLY, date(2026, 4, 3))
    client.force_login(user)
    period = {"from": "2026-04-20", "to": "2026-05-03"}
    bulk_url = reverse("schedules:todo_bulk_status")
    todos = client.get(bulk_url, period).context["todos"]
    assert [t.period for t in todos] == ["4月24日", "5月1日"]

    client.post(bulk_url, {**period, "status": "done", "todo": [todos[1].key]})
    completion = CareScheduleCompletion.objects.get()
    assert completion.source_ref == todos[1].source_ref
    assert completion.year_month == date(2026, 5, 1)


def test_review_lists_each_missed_week(client, user, make):
    make(RepeatType.WEEKLY, date(2026, 4, 1))
    client.force_login(user)
    res = client.get(reverse("schedules:review"), {"year": 2026, "month": 4})
    html = res.content.decode()
    assert len(res.context["pending_todos"]) == 5
    for todo in res.context["pending_todos"]:
        assert reverse("schedules:todo_complete", args=[todo.source_type, todo.source_ref]) in html


def test_assistant_list_todos_shows_each_occurrence(user, make):
    make(RepeatType.WEEKLY, date(2026, 4, 1))
    second = compose_monthly_todos(user, APRIL)[1]
    mark_todo_done(user, second.source_type, second.source_ref, APRIL)
    rows = Toolbox(user).list_todos(month="2026-04")["やること"]
    assert [(row["時期"], row["状況"]) for row in rows] == [
        ("4月1日", "未対応"),
        ("4月15日", "未対応"),
        ("4月22日", "未対応"),
        ("4月29日", "未対応"),
        ("4月8日", "完了"),
    ]


# ---------------------------------------------------------------------------
# フォーム
# ---------------------------------------------------------------------------
def _form_data(plant, **extra):
    return {
        "bonsai": plant.pk,
        "task_type": "watering",
        "start_date": "2026-04-01",
        "is_active": "on",
        **extra,
    }


def test_custom_repeat_cannot_be_chosen_for_new_schedules(user, plant):
    form = CareScheduleForm(_form_data(plant, repeat_type="custom"), user=user)
    assert "repeat_type" in form.errors
    assert CareScheduleForm(_form_data(plant, repeat_type="weekly"), user=user).is_valid()


def test_existing_custom_schedule_can_still_be_saved(user, plant, make):
    sched = make(RepeatType.CUSTOM, date(2026, 4, 1))
    data = _form_data(plant, repeat_type="custom", title="直した題名")
    form = CareScheduleForm(data, instance=sched, user=user)
    assert form.is_valid(), form.errors
    assert form.save().repeat_type == RepeatType.CUSTOM


# ---------------------------------------------------------------------------
# 起点の変更・次の予定日・期間の表示
# ---------------------------------------------------------------------------
def _edit_next_run(client, sched, day):
    res = client.post(
        reverse("schedules:edit", kwargs={"pk": sched.pk}),
        {
            "bonsai": sched.bonsai_id,
            "task_type": sched.task_type,
            "title": sched.title,
            "start_date": sched.start_date,
            "repeat_type": sched.repeat_type,
            "next_run_at": day,
            "is_active": "on",
        },
    )
    assert res.status_code == 302


def _done_days(user):
    return [t.period_start.day for t in compose_monthly_todos(user, APRIL) if t.is_done]


@pytest.mark.parametrize(("done_day", "new_day"), [(8, 8), (1, 15), (15, 8)])
def test_moving_the_origin_keeps_completions_on_their_day(client, user, make, done_day, new_day):
    """次回予定日を進めても、完了は済ませた日の回に付いたままで、別の回へ移らない。"""
    client.force_login(user)
    sched = make(RepeatType.WEEKLY, APRIL)
    todo = next(t for t in compose_monthly_todos(user, APRIL) if t.period_start.day == done_day)
    mark_todo_done(user, todo.source_type, todo.source_ref, APRIL)

    _edit_next_run(client, sched, date(2026, 4, new_day))
    assert _done_days(user) == ([done_day] if done_day >= new_day else [])
    _edit_next_run(client, sched, APRIL)
    assert _done_days(user) == [done_day]


@pytest.mark.parametrize(
    ("repeat_type", "origin", "expected"),
    [
        (RepeatType.NONE, date(2026, 4, 1), date(2026, 4, 1)),
        (RepeatType.DAILY, date(2026, 4, 1), date(2026, 9, 20)),
        (RepeatType.WEEKLY, date(2026, 4, 1), date(2026, 9, 23)),
        (RepeatType.MONTHLY, date(2026, 1, 31), date(2026, 9, 30)),
        (RepeatType.YEARLY, date(2026, 4, 1), date(2027, 4, 1)),
        (RepeatType.YEARLY, date(2024, 2, 29), date(2027, 2, 28)),
        (RepeatType.WEEKLY, date(2026, 12, 1), date(2026, 12, 1)),
    ],
)
def test_next_date_of_a_schedule(make, repeat_type, origin, expected):
    assert next_schedule_date(make(repeat_type, origin), date(2026, 9, 20)) == expected


def test_plant_page_shows_the_next_occurrence(client, user, plant, make, monkeypatch):
    client.force_login(user)
    make(RepeatType.WEEKLY, APRIL)
    _today(monkeypatch, date(2026, 9, 20))
    html = client.get(
        reverse("bonsai:detail", kwargs={"pk": plant.pk}) + "?tab=schedules"
    ).content.decode()
    assert "次回 2026/09/23" in html


def test_range_over_two_months_shows_the_month(user, make):
    make(RepeatType.DAILY, APRIL)
    make(RepeatType.WEEKLY, APRIL)
    todos = compose_todos_for_range(user, date(2026, 4, 27), date(2026, 5, 6))
    assert {t.period for t in todos} == {"4月・毎日", "5月・毎日", "4月29日", "5月6日"}
