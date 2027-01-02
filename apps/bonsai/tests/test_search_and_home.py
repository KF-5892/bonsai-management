"""グローバル検索とホーム改修（期間切替 / 表示切替 / 最近の活動）のテスト。"""

from __future__ import annotations

from datetime import date, timedelta

from django.urls import reverse
from django.utils import timezone

from apps.articles.models import ArticleStatus, HelpArticle
from apps.bonsai.models import BonsaiPlant, BonsaiSpecies, SpeciesCategory, Tag
from apps.bonsai.tests.factories import create_species
from apps.logs.models import CareLog
from apps.schedules.models import CareSchedule, RepeatType
from apps.schedules.services import compose_monthly_todos, mark_todo_done


def test_search_requires_login(client):
    res = client.get(reverse("search"))
    assert res.status_code == 302


def test_search_finds_plants_logs_and_articles(client, user, bonsai_species):
    plant = BonsaiPlant.objects.create(user=user, species=bonsai_species, name="黒松 太郎")
    CareLog.objects.create(user=user, bonsai=plant, task_type="watering", notes="黒松に水やり")
    HelpArticle.objects.create(
        title="黒松の育て方",
        slug="kuromatsu",
        body="本文",
        status=ArticleStatus.PUBLISHED,
        author=user,
    )
    client.force_login(user)

    res = client.get(reverse("search"), {"q": "黒松"})
    assert res.status_code == 200
    assert [p.name for p in res.context["plants"]] == ["黒松 太郎"]
    assert len(res.context["logs"]) == 1
    assert len(res.context["articles"]) == 1
    # 品種マスタ「テスト黒松」も横断検索の対象になる
    assert [s.name for s in res.context["species_list"]] == ["テスト黒松"]
    assert res.context["total_count"] == 4


def test_search_excludes_other_users_data(client, user, other_user, bonsai_species):
    BonsaiPlant.objects.create(user=other_user, species=bonsai_species, name="他人の黒松")
    client.force_login(user)
    res = client.get(reverse("search"), {"q": "黒松"})
    assert res.context["plants"] == []


def test_home_week_range_filters_todos(client, user, bonsai_species):
    """今週切替では、期間に重なるスケジュールだけが残る。"""
    plant = BonsaiPlant.objects.create(user=user, species=bonsai_species, name="黒松 太郎")
    today = timezone.localdate()
    monday = today - timedelta(days=today.weekday())
    in_week = monday + timedelta(days=1)
    # 同月内で今週から外れる日を選ぶ
    around = (monday - timedelta(days=1), monday + timedelta(days=7))
    out_of_week = next(day for day in around if day.month == today.month)

    CareSchedule.objects.create(
        user=user,
        bonsai=plant,
        task_type="watering",
        title="今週の作業",
        repeat_type=RepeatType.NONE,
        start_date=in_week,
        next_run_at=in_week,
    )
    CareSchedule.objects.create(
        user=user,
        bonsai=plant,
        task_type="watering",
        title="週外の作業",
        repeat_type=RepeatType.NONE,
        start_date=out_of_week,
        next_run_at=out_of_week,
    )
    client.force_login(user)

    res = client.get(reverse("bonsai:home"), {"range": "week"})
    titles = [t.title for t in res.context["todos"]]
    assert "今週の作業" in titles
    assert "週外の作業" not in titles
    assert res.context["range_mode"] == "week"


def test_home_custom_range(client, user, bonsai_species):
    plant = BonsaiPlant.objects.create(user=user, species=bonsai_species, name="黒松 太郎")
    CareSchedule.objects.create(
        user=user,
        bonsai=plant,
        task_type="watering",
        title="4/15 の作業",
        repeat_type=RepeatType.NONE,
        start_date=date(2026, 4, 15),
        next_run_at=date(2026, 4, 15),
    )
    client.force_login(user)

    res = client.get(
        reverse("bonsai:home"), {"range": "custom", "from": "2026-04-14", "to": "2026-04-16"}
    )
    assert [t.title for t in res.context["todos"]] == ["4/15 の作業"]

    res = client.get(
        reverse("bonsai:home"), {"range": "custom", "from": "2026-04-01", "to": "2026-04-05"}
    )
    assert res.context["todos"] == []


def test_home_group_by_species_and_tag(client, user):
    conifer = BonsaiSpecies.objects.create(
        slug="kuromatsu", name="黒松", category=SpeciesCategory.CONIFER
    )
    broadleaf = BonsaiSpecies.objects.create(
        slug="kaede", name="楓", category=SpeciesCategory.BROADLEAF
    )
    pine = BonsaiPlant.objects.create(user=user, species=conifer, name="黒松 太郎")
    BonsaiPlant.objects.create(user=user, species=broadleaf, name="楓 花子")
    tag = Tag.objects.create(user=user, name="ベランダ")
    pine.tags.add(tag)
    client.force_login(user)

    res = client.get(reverse("bonsai:home"), {"view": "species"})
    groups = {name: [p.name for p in plants] for name, plants in res.context["plant_groups"]}
    assert groups == {"黒松": ["黒松 太郎"], "楓": ["楓 花子"]}

    res = client.get(reverse("bonsai:home"), {"view": "tag"})
    groups = {name: [p.name for p in plants] for name, plants in res.context["plant_groups"]}
    assert groups == {"ベランダ": ["黒松 太郎"], "タグなし": ["楓 花子"]}

    # 既定はカード表示（単一グループ）
    res = client.get(reverse("bonsai:home"))
    assert res.context["view_mode"] == "card"
    assert len(res.context["plant_groups"]) == 1


def test_home_does_not_show_recent_activities(client, user, bonsai_species):
    """最近の活動はホームに出さない（記録一覧で見る）。"""
    plant = BonsaiPlant.objects.create(user=user, species=bonsai_species, name="黒松 太郎")
    CareLog.objects.create(user=user, bonsai=plant, task_type="watering", notes="水やり")
    client.force_login(user)
    res = client.get(reverse("bonsai:home"))
    assert "recent_activities" not in res.context
    assert "最近の活動" not in res.content.decode()


def test_home_filters_keep_scroll_position(client, user, bonsai_species):
    """絞り込みリンクはアンカーで飛ばさず、スクロール位置の復元スクリプトを持つ。"""
    BonsaiPlant.objects.create(user=user, species=bonsai_species, name="黒松 太郎")
    client.force_login(user)
    res = client.get(reverse("bonsai:home"), {"viewing": "all"})
    html = res.content.decode()
    assert "home.scroll" in html
    assert "#viewing" not in res.context["viewing_owned_url"]
    # マイ盆栽の絞り込みでも見ごろの切替を保つ
    assert "?status=good&amp;viewing=all" in html


def test_home_has_section_nav(client, user, bonsai_species):
    """ホーム上部の切替バーから、各セクションへ直接移動できる（盆栽が未登録でも出す）。"""
    client.force_login(user)
    for _ in range(2):
        html = client.get(reverse("bonsai:home")).content.decode()
        for section_id in ("todos", "viewing", "plants"):
            assert f'<a href="#{section_id}"' in html
            assert html.count(f'<section id="{section_id}"') == 1
        # 複数行に書いた {# #} はコメントにならず、本文として表示されてしまう
        assert "{#" not in html and "#}" not in html
        BonsaiPlant.objects.create(user=user, species=bonsai_species, name="黒松 太郎")


# ---------------------------------------------------------------------------
# やることの表示切替（盆栽ごと / 作業ごと）
# ---------------------------------------------------------------------------
def test_home_todos_switch_between_bonsai_and_task_groups(client, user):
    month = timezone.localdate().month
    species = create_species(
        slug="home-group-pine",
        name="黒松",
        tasks=[{"month": month, "task_type": "fertilizing", "description": "置き肥"}],
    )
    BonsaiPlant.objects.create(user=user, name="松A", species=species)
    BonsaiPlant.objects.create(user=user, name="松B", species=species)
    client.force_login(user)

    res = client.get(reverse("bonsai:home"))
    assert res.context["todo_group_mode"] == "bonsai"
    assert [g.label for g in res.context["todo_groups"] if g.bonsai_id] == ["松A", "松B"]

    res = client.get(reverse("bonsai:home"), {"todo_view": "task", "range": "month"})
    assert res.context["todo_group_mode"] == "task"
    group = next(g for g in res.context["todo_groups"] if g.label == "施肥")
    assert [t.bonsai_name for t in group.todos] == ["松A", "松B"]
    # 切替リンクはほかの条件を保つ
    urls = [url for _value, _label, url in res.context["todo_group_modes"]]
    assert all("range=month" in url for url in urls)

    # 選択はやること一覧とも共有され、マイ盆栽の ?view= とは干渉しない
    assert client.get(reverse("schedules:list")).context["group_mode"] == "task"
    res = client.get(reverse("bonsai:home"), {"view": "species"})
    assert res.context["todo_group_mode"] == "task"
    assert res.context["view_mode"] == "species"


def test_home_todos_can_be_filtered(client, user):
    month = timezone.localdate().month
    pine = create_species(
        slug="home-filter-pine",
        name="黒松",
        tasks=[
            {"month": month, "task_type": "fertilizing", "description": "置き肥"},
            {"month": month, "task_type": "pruning", "description": "剪定"},
        ],
    )
    BonsaiPlant.objects.create(user=user, name="松A", species=pine, health_status="good")
    plant_b = BonsaiPlant.objects.create(user=user, name="松B", species=pine, health_status="watch")
    client.force_login(user)

    def pairs(res):
        return sorted((t.bonsai_name, t.task_type) for t in res.context["todos"] if t.bonsai_name)

    res = client.get(reverse("bonsai:home"), {"todo_task_type": "pruning"})
    assert pairs(res) == [("松A", "pruning"), ("松B", "pruning")]
    assert res.context["todo_filter_active"]
    assert res.context["todo_total"] == 2

    # 作業種別は複数選択できる
    res = client.get(reverse("bonsai:home"), {"todo_task_type": ["pruning", "fertilizing"]})
    assert pairs(res) == [
        ("松A", "fertilizing"),
        ("松A", "pruning"),
        ("松B", "fertilizing"),
        ("松B", "pruning"),
    ]
    checked = [o["label"] for o in res.context["task_type_options"] if o["checked"]]
    assert checked == ["施肥", "剪定"]
    # 期間の切替は複数選択を保ち、条件クリアは外す
    assert "todo_task_type=pruning&todo_task_type=fertilizing" in res.context["range_week_url"]
    assert "todo_task_type" not in res.context["todo_filter_clear_url"]

    # マイ盆栽の ?status=（健康状態）とは別の条件として扱う
    res = client.get(
        reverse("bonsai:home"),
        {"todo_bonsai": plant_b.pk, "status": "good", "range": "week", "todos": "all"},
    )
    assert {name for name, _task in pairs(res)} <= {"松B"}
    assert [p.name for p in res.context["plants"]] == ["松A"]
    # 絞り込みフォームと条件クリアは、ほかの条件を保つ
    assert ("status", "good") in res.context["todo_filter_hidden"]
    assert ("range", "week") in res.context["todo_filter_hidden"]
    assert "todo_bonsai" not in res.context["todo_filter_clear_url"]
    assert "status=good" in res.context["todo_filter_clear_url"]
    # 期間の切替は絞り込みを保つ
    assert f"todo_bonsai={plant_b.pk}" in res.context["range_month_url"]

    # ステータスは複数選択。既定は未対応・処理中で、完了は隠す
    listed = [t for t in client.get(reverse("bonsai:home")).context["todos"] if t.bonsai_name]
    first, second = listed[0], listed[1]
    for todo, status in ((first, "in_progress"), (second, "done")):
        client.post(
            reverse(
                "schedules:todo_status",
                kwargs={"source_type": todo.source_type, "source_ref": todo.source_ref},
            ),
            data={"year": timezone.localdate().year, "month": month, "status": status},
        )

    res = client.get(reverse("bonsai:home"))
    refs = {t.source_ref for t in res.context["todos"]}
    assert first.source_ref in refs and second.source_ref not in refs
    # 完了は隠しても件数には数える
    assert res.context["todo_done"] == 1
    assert res.context["todo_total"] == len(res.context["todos"]) + 1

    res = client.get(reverse("bonsai:home"), {"todo_status": ["in_progress", "done"]})
    assert {t.source_ref for t in res.context["todos"]} == {first.source_ref, second.source_ref}
    chips = {chip["value"]: chip for chip in res.context["status_chips"]}
    assert [chips[v]["active"] for v in ("pending", "in_progress", "done")] == [False, True, True]
    assert chips["pending"]["url"].endswith("#todos")
    # 絞り込みフォームはステータスの選択（複数）を引き継ぐ
    hidden = res.context["todo_filter_hidden"]
    assert ("todo_status", "in_progress") in hidden and ("todo_status", "done") in hidden
    html = res.content.decode()
    assert 'aria-label="表示するステータス"' in html
    assert 'name="todo_task_type"' in html


def test_home_links_to_bulk_status_screen_for_the_current_range(client, user):
    from apps.schedules.services import current_week_range

    today = timezone.localdate()
    week_start, week_end = current_week_range(today)
    plant = BonsaiPlant.objects.create(user=user, name="松A")
    for title, run_at in (("今週の作業", today), ("範囲外の作業", week_end + timedelta(days=40))):
        CareSchedule.objects.create(
            bonsai=plant,
            user=user,
            task_type="watering",
            title=title,
            repeat_type=RepeatType.NONE,
            start_date=run_at,
            next_run_at=run_at,
            is_active=True,
        )
    client.force_login(user)

    res = client.get(reverse("bonsai:home"), {"range": "week", "todo_bonsai": plant.pk})
    url = res.context["bulk_status_url"]
    assert f"from={week_start.isoformat()}" in url and f"to={week_end.isoformat()}" in url
    assert f"bonsai={plant.pk}" in url
    assert "まとめて変更する" in res.content.decode()

    bulk = client.get(url)
    assert [t.title for t in bulk.context["todos"]] == ["今週の作業"]
    assert bulk.context["next_url"].endswith("#todos")

    # 週をまたぐ期間でも、それぞれの月の完了として記録される
    todo = bulk.context["todos"][0]
    res = client.post(
        reverse("schedules:todo_bulk_status"),
        data={
            "from": week_start.isoformat(),
            "to": week_end.isoformat(),
            "todo": [todo.key],
            "status": "done",
            "next": bulk.context["next_url"],
        },
    )
    assert res.url == bulk.context["next_url"]
    res = client.get(reverse("bonsai:home"), {"range": "week", "todo_status": "done"})
    assert [t.title for t in res.context["todos"]] == ["今週の作業"]


def test_home_next_task_is_the_earliest_undone_one(client, user, monkeypatch):
    """「次の作業」は時期の早い順。旬を過ぎた未対応の作業も、やり残しとして先に出す。"""
    monkeypatch.setattr(timezone, "localdate", lambda *args: date(2026, 4, 20))
    species = create_species(
        slug="boke",
        name="ボケ",
        tasks=[
            {"month": 4, "period": "下旬", "task_type": "fertilizing", "description": "施す。"},
            {"month": 4, "period": "上旬", "task_type": "pruning", "description": "切る。"},
        ],
    )
    BonsaiPlant.objects.create(user=user, species=species, name="一号")
    client.force_login(user)

    def next_task() -> str:
        return client.get(reverse("bonsai:home")).context["plants"][0].next_task["label"]

    assert next_task() == "剪定（上旬）"
    todo = compose_monthly_todos(user, date(2026, 4, 1))[0]
    mark_todo_done(user, todo.source_type, todo.source_ref, date(2026, 4, 1))
    assert next_task() == "施肥（下旬）"
