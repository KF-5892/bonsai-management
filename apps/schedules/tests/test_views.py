"""schedules アプリのビュー最小スモークテスト。"""

from __future__ import annotations

import re

import pytest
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


# ---------------------------------------------------------------------------
# 作業ステータス（未対応 / 処理中 / 完了）
# ---------------------------------------------------------------------------
ALL_STATUSES = {"status": ["pending", "in_progress", "done"]}


def _todos_by_plant(client, params=None):
    """5 月のやることを (盆栽名, 作業種別) で引けるようにして返す（既定は全ステータスを表示）。"""
    params = ALL_STATUSES if params is None else params
    res = client.get(reverse("schedules:list"), {"year": 2026, "month": 5, **params})
    return res, {(t.bonsai_name, t.task_type): t for t in res.context["todos"]}


def _post_status(client, todo, status, **extra):
    return client.post(
        reverse(
            "schedules:todo_status",
            kwargs={"source_type": todo.source_type, "source_ref": todo.source_ref},
        ),
        data={"year": 2026, "month": 5, "status": status, **extra},
    )


def test_todo_status_cycles_through_three_states(client, user):
    _make_plants(user)
    client.force_login(user)
    _res, todos = _todos_by_plant(client)
    target = todos[("松A", "fertilizing")]
    assert target.status == "pending"
    assert target.status_label == "未対応"

    res = _post_status(client, target, "in_progress", next="/schedules/?year=2026&month=5")
    assert res.status_code == 302
    assert res.url == "/schedules/?year=2026&month=5"
    res, todos = _todos_by_plant(client)
    assert todos[("松A", "fertilizing")].status == "in_progress"
    assert todos[("松A", "fertilizing")].status_label == "処理中"
    # 同じ品種の別の鉢には波及しない
    assert todos[("松B", "fertilizing")].status == "pending"
    # 処理中 → 未対応 → 完了 の順に並ぶ
    assert res.context["todos"][0].status == "in_progress"

    _post_status(client, target, "done")
    _res, todos = _todos_by_plant(client)
    assert todos[("松A", "fertilizing")].is_done

    _post_status(client, target, "pending")
    _res, todos = _todos_by_plant(client)
    assert todos[("松A", "fertilizing")].status == "pending"


def test_todo_status_rejects_unknown_status_and_external_next(client, user):
    _make_plants(user)
    client.force_login(user)
    _res, todos = _todos_by_plant(client)
    target = todos[("松A", "fertilizing")]

    res = _post_status(client, target, "skipped", next="https://example.com/")
    assert res.url == reverse("schedules:list")
    _res, todos = _todos_by_plant(client)
    assert todos[("松A", "fertilizing")].status == "pending"


def test_todo_status_change_keeps_the_linked_log(client, user):
    from datetime import date

    from apps.bonsai.models import BonsaiPlant
    from apps.logs.models import CareLog
    from apps.schedules.models import CareScheduleCompletion
    from apps.schedules.services import mark_todo_done, set_todo_status

    _make_plants(user)
    plant = BonsaiPlant.objects.get(user=user, name="松A")
    log = CareLog.objects.create(bonsai=plant, user=user, task_type="fertilizing")
    client.force_login(user)
    _res, todos = _todos_by_plant(client)
    target = todos[("松A", "fertilizing")]
    ym = date(2026, 5, 1)
    mark_todo_done(user, target.source_type, target.source_ref, ym, log=log, bonsai=plant)

    set_todo_status(user, target.source_type, target.source_ref, ym, "in_progress")

    completion = CareScheduleCompletion.objects.get(user=user, source_ref=target.source_ref)
    assert completion.status == "in_progress"
    assert completion.log == log
    assert completion.bonsai == plant


def test_schedules_list_hides_done_by_default(client, user):
    _make_plants(user)
    client.force_login(user)
    _res, todos = _todos_by_plant(client)
    _post_status(client, todos[("松A", "fertilizing")], "in_progress")
    _post_status(client, todos[("松B", "fertilizing")], "done")

    # 既定: 未対応と処理中だけ。完了は隠すが、件数には数える
    res, todos = _todos_by_plant(client, {})
    assert ("松A", "fertilizing") in todos
    assert ("もみじC", "fertilizing") in todos
    assert ("松B", "fertilizing") not in todos
    assert res.context["total_count"] == len(todos) + 1
    assert res.context["pending_count"] == len(todos)
    chips = {chip["value"]: chip for chip in res.context["status_chips"]}
    assert [chips[v]["active"] for v in ("pending", "in_progress", "done")] == [True, True, False]
    assert chips["in_progress"]["count"] == 1
    assert chips["done"]["count"] == 1
    # 既定のときは URL にステータスを付けない
    assert res.context["status_params"] == []
    assert "status=" not in res.context["filter_query"]


def test_schedules_list_filters_by_multiple_statuses(client, user):
    _make_plants(user)
    client.force_login(user)
    _res, todos = _todos_by_plant(client)
    _post_status(client, todos[("松A", "fertilizing")], "in_progress")
    _post_status(client, todos[("松B", "fertilizing")], "done")

    _res, todos = _todos_by_plant(client, {"status": "in_progress"})
    assert list(todos) == [("松A", "fertilizing")]

    res, todos = _todos_by_plant(client, {"status": ["in_progress", "done"]})
    assert sorted(todos) == [("松A", "fertilizing"), ("松B", "fertilizing")]
    assert res.context["status_params"] == ["in_progress", "done"]
    # 月の切替リンクは選択を保つ
    assert "&status=in_progress&status=done" in res.context["filter_query"]

    # 不正な値だけなら既定に戻す
    res, todos = _todos_by_plant(client, {"status": "bogus"})
    assert ("松B", "fertilizing") not in todos
    assert res.context["status_params"] == []


def test_status_chips_toggle_one_status_at_a_time(client, user):
    _make_plants(user)
    client.force_login(user)

    res, _todos = _todos_by_plant(client, {"task_type": "fertilizing"})
    chips = {chip["value"]: chip["url"] for chip in res.context["status_chips"]}
    # 完了を足すと 3 つとも選択、未対応を外すと処理中だけ。ほかの条件は保つ
    assert chips["done"].endswith("&status=pending&status=in_progress&status=done")
    assert chips["pending"].endswith("&status=in_progress")
    assert all("task_type=fertilizing" in url and "month=5" in url for url in chips.values())

    res, _todos = _todos_by_plant(client, {"status": ["pending", "in_progress", "done"]})
    chips = {chip["value"]: chip["url"] for chip in res.context["status_chips"]}
    # 完了を外すと既定に戻るので、URL からステータスが消える
    assert "status=" not in chips["done"]

    # 最後の 1 つは外せない（外すと何も表示されなくなるため）
    res, _todos = _todos_by_plant(client, {"status": "done"})
    chips = {chip["value"]: chip["url"] for chip in res.context["status_chips"]}
    assert chips["done"].endswith("status=done")


def test_todo_export_writes_status_label(client, user):
    _make_plants(user)
    client.force_login(user)
    _res, todos = _todos_by_plant(client)
    _post_status(client, todos[("松A", "fertilizing")], "in_progress")
    res = client.get(reverse("schedules:export"), {"year": 2026, "month": 5})
    body = res.content.decode("utf-8-sig")
    assert "処理中" in body and "未対応" in body


# ---------------------------------------------------------------------------
# 作業種別の複数選択
# ---------------------------------------------------------------------------
def test_schedules_list_filters_by_multiple_task_types(client, user):
    from apps.bonsai.models import BonsaiPlant
    from apps.schedules.models import CareSchedule

    _make_plants(user)
    plant = BonsaiPlant.objects.get(user=user, name="松A")
    CareSchedule.objects.create(
        bonsai=plant,
        user=user,
        task_type="watering",
        title="水やり",
        start_date="2026-05-10",
        next_run_at="2026-05-10",
        is_active=True,
    )
    client.force_login(user)

    def task_types(params):
        res, todos = _todos_by_plant(client, params)
        return res, sorted({task for _name, task in todos})

    # 選ばなければすべて
    res, found = task_types({})
    assert {"bud_pinching", "fertilizing", "watering"} <= set(found)
    assert not res.context["filter_active"]
    # 選択肢は、その月のやることにある種別だけ（TaskType の定義順）
    labels = [option["label"] for option in res.context["task_type_options"]]
    assert labels[:3] == ["潅水", "施肥", "芽摘み"]
    assert "剪定" not in labels

    _res, found = task_types({"task_type": "watering"})
    assert found == ["watering"]

    # 複数選ぶと、いずれかに当てはまるものを表示する
    res, found = task_types({"task_type": ["watering", "bud_pinching"]})
    assert found == ["bud_pinching", "watering"]
    assert res.context["filter_active"]
    checked = {o["label"] for o in res.context["task_type_options"] if o["checked"]}
    assert checked == {"潅水", "芽摘み"}
    # 月の切替リンクは選択を保つ
    assert "&task_type=watering&task_type=bud_pinching" in res.context["filter_query"]
    html = res.content.decode()
    assert 'name="task_type" value="watering"' in html

    # ステータスの複数選択と組み合わせられる
    _res, todos = _todos_by_plant(client, {"task_type": "watering"})
    _post_status(client, todos[("松A", "watering")], "done")
    _res, found = task_types({"task_type": ["watering", "bud_pinching"]})
    assert found == ["bud_pinching"]
    _res, found = task_types({"task_type": ["watering", "bud_pinching"], "status": "done"})
    assert found == ["watering"]

    # その月に無い種別を選んでいても、選択肢には残して外せるようにする
    res, found = task_types({"task_type": "pruning"})
    assert found == []
    assert any(o["label"] == "剪定" and o["checked"] for o in res.context["task_type_options"])


# ---------------------------------------------------------------------------
# ステータスをまとめて変更（専用画面）
# ---------------------------------------------------------------------------
def _bulk_post(client, todos, status, **extra):
    data = {"year": 2026, "month": 5, "todo": [t.key for t in todos], **extra}
    if status:
        data["status"] = status
    return client.post(reverse("schedules:todo_bulk_status"), data=data)


def test_list_links_to_bulk_status_screen_with_current_filters(client, user):
    _make_plants(user)
    client.force_login(user)
    res = client.get(
        reverse("schedules:list"),
        {"year": 2026, "month": 5, "task_type": "fertilizing", "status": ["pending", "done"]},
    )
    url = res.context["bulk_status_url"]
    assert url.startswith(reverse("schedules:todo_bulk_status") + "?")
    assert "まとめて変更する" in res.content.decode()

    bulk = client.get(url)
    assert bulk.status_code == 200
    # 期間・絞り込みを引き継ぎ、確定後は元の画面へ戻る
    assert {t.task_type for t in bulk.context["todos"]} == {"fertilizing"}
    assert len(bulk.context["todos"]) == 3
    assert bulk.context["next_url"].startswith(reverse("schedules:list") + "?year=2026")
    html = bulk.content.decode()
    assert html.count('type="checkbox" name="todo"') == 3
    assert html.count('type="radio" name="status"') == 3
    # 専用画面のチップには「まとめて変更する」を出さない
    assert "まとめて変更する" not in html


def test_bulk_status_changes_only_selected_todos(client, user):
    _make_plants(user)
    client.force_login(user)
    _res, todos = _todos_by_plant(client)
    chosen = [todos[("松A", "fertilizing")], todos[("もみじC", "fertilizing")]]

    res = _bulk_post(client, chosen, "in_progress", next="/schedules/?year=2026&month=5")
    assert res.status_code == 302
    assert res.url == "/schedules/?year=2026&month=5"

    _res, todos = _todos_by_plant(client)
    assert todos[("松A", "fertilizing")].status == "in_progress"
    assert todos[("もみじC", "fertilizing")].status == "in_progress"
    assert todos[("松B", "fertilizing")].status == "pending"
    assert todos[("松A", "bud_pinching")].status == "pending"

    # 完了にしたものを、まとめて未対応へ戻せる
    _bulk_post(client, list(todos.values()), "done")
    _res, todos = _todos_by_plant(client)
    assert all(t.is_done for t in todos.values())
    _bulk_post(client, list(todos.values()), "pending")
    _res, todos = _todos_by_plant(client)
    assert all(t.status == "pending" for t in todos.values())


def test_bulk_status_requires_selection_and_status(client, user):
    from django.contrib.messages import get_messages

    _make_plants(user)
    client.force_login(user)
    _res, todos = _todos_by_plant(client)
    target = todos[("松A", "fertilizing")]
    back = reverse("schedules:todo_bulk_status") + "?year=2026&month=5"

    res = _bulk_post(client, [], "done", self=back)
    assert res.url == back
    res = _bulk_post(client, [target], "", self=back)
    assert res.url == back
    res = _bulk_post(client, [target], "skipped", self=back)
    assert res.url == back
    assert len(list(get_messages(res.wsgi_request))) == 3

    _res, todos = _todos_by_plant(client)
    assert todos[("松A", "fertilizing")].status == "pending"


def test_bulk_status_ignores_unknown_and_other_users_todos(client, user, other_user):
    from apps.schedules.models import CareScheduleCompletion

    _make_plants(user)
    client.force_login(user)
    _res, todos = _todos_by_plant(client)
    target = todos[("松A", "fertilizing")]

    res = client.post(
        reverse("schedules:todo_bulk_status"),
        data={
            "year": 2026,
            "month": 5,
            "status": "done",
            "todo": [target.key, "species_task|species_task:nope:5:0:nope|2026-05", "broken"],
            "next": "https://example.com/",
        },
    )
    # 外部サイトへは戻さない
    assert res.url == reverse("schedules:list")
    # その期間に実在する ToDo だけが変わる
    assert list(CareScheduleCompletion.objects.values_list("source_ref", flat=True)) == [
        target.source_ref
    ]
    assert not CareScheduleCompletion.objects.filter(user=other_user).exists()


def test_bulk_status_requires_login(client):
    assert client.get(reverse("schedules:todo_bulk_status")).status_code == 302
    assert client.post(reverse("schedules:todo_bulk_status")).status_code == 302


def test_bulk_status_screen_is_a_table(client, user):
    _make_plants(user)
    client.force_login(user)

    def rows(view):
        res = client.get(
            reverse("schedules:todo_bulk_status"), {"year": 2026, "month": 5, "view": view}
        )
        return res, [
            (t.bonsai_name, t.task_type_label) for t in res.context["todos"] if t.bonsai_name
        ]

    res, by_bonsai = rows("bonsai")
    html = res.content.decode()
    for heading in ("盆栽名", "作業名", "作業概要", "ステータス"):
        assert f">{heading}</th>" in html
    assert html.count("<tr") == len(res.context["todos"]) + 1
    # 並びは表示方法に合わせる（盆栽ごと: 盆栽名の順 / 作業ごと: 作業の順）
    assert by_bonsai == [
        ("もみじC", "施肥"),
        ("松A", "施肥"),
        ("松A", "芽摘み"),
        ("松B", "施肥"),
        ("松B", "芽摘み"),
    ]
    _res, by_task = rows("task")
    assert by_task == [
        ("もみじC", "施肥"),
        ("松A", "施肥"),
        ("松B", "施肥"),
        ("松A", "芽摘み"),
        ("松B", "芽摘み"),
    ]


@pytest.mark.parametrize("name", ["schedules:list", "bonsai:home"])
def test_todo_status_can_be_changed_in_place(client, user, name):
    """static/js/todo_status.js が差し替える部分が、やることの有無によらず画面にある。"""
    client.force_login(user)
    parts = {"chips", "results"} | ({"summary"} if name == "bonsai:home" else set())
    empty = client.get(reverse(name)).content.decode()
    _make_plants(user)
    filled = client.get(reverse(name), ALL_STATUSES).content.decode()
    for html in (empty, filled):
        assert set(re.findall(r'data-live="(\w+)"', html)) == parts
        assert html.count("data-live=") == len(parts)
        assert 'id="todo-snackbar"' in html
        assert "js/todo_status.js" in html
