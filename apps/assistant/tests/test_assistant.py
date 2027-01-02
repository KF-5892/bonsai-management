"""AI 相談のテスト。AI の代わりに、決めた返事を順に返す偽物を使う（外部へは接続しない）。"""

from __future__ import annotations

import io
import json
from datetime import date, datetime, timedelta
from urllib.error import HTTPError

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.articles.models import ArticleStatus, HelpArticle
from apps.assistant.models import AssistantUsage
from apps.assistant.services import limits, llm
from apps.assistant.services.access import give_consent, has_consented
from apps.assistant.services.chat import MAX_ROUNDS, ask, calendar_note, drop_unsourced_dilution
from apps.assistant.services.drafts import DraftError, build_draft, save_draft
from apps.assistant.services.grounding import (
    CARE_NOT_FOUND,
    NOT_FOUND,
    REMOVED_NOTE,
    drop_unsourced,
)
from apps.assistant.services.llm import AssistantError, DailyLimitReached, Reply, ToolCall
from apps.assistant.services.passages import article_passages
from apps.assistant.services.tools import TOOLS, Toolbox
from apps.assistant.views import SESSION_KEY
from apps.bonsai.models import BonsaiPlant
from apps.bonsai.tests.factories import create_species
from apps.logs.models import CareLog, Pesticide
from apps.schedules.models import CareSchedule, CareScheduleCompletion, MonthlyAdvice
from apps.schedules.services import compose_monthly_todos

URL = "/assistant/"


class FakeModel:
    def __init__(self, *replies: Reply) -> None:
        self.replies = list(replies)
        self.requests: list[tuple[list, list]] = []

    def complete(self, messages, tools, *, timeout, must_call=False, thinking=None):
        self.requests.append((list(messages), tools))
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


def call(name: str, /, **arguments) -> Reply:
    return Reply("", [ToolCall("c1", name, json.dumps(arguments, ensure_ascii=False))])


def run(toolbox: Toolbox, name: str, /, **arguments) -> dict:
    return json.loads(toolbox.run(name, json.dumps(arguments)))


@pytest.fixture
def configured(settings):
    settings.AI_CHAT_BASE_URL = "https://ai.invalid/v1"
    settings.AI_CHAT_API_TOKEN = "test-token"


@pytest.fixture
def enabled(configured, user):
    """接続の設定があり、利用を許可され、外部送信にも同意している状態。"""
    user.ai_chat_allowed = True
    user.save()
    give_consent(user)


@pytest.fixture
def plant(user):
    month = timezone.localdate().month
    species = create_species(
        slug="kuromatsu",
        name="黒松",
        tasks=[{"month": month, "task_type": "watering", "description": "乾いたら水をやる。"}],
    )
    return BonsaiPlant.objects.create(user=user, name="太郎", species=species)


@pytest.fixture
def fake(monkeypatch):
    def install(*replies: Reply) -> FakeModel:
        model = FakeModel(*replies)
        monkeypatch.setattr("apps.assistant.services.chat.get_chat_model", lambda: model)
        return model

    return install


# -- 入口 -------------------------------------------------------------------
def test_hidden_without_settings(client, user, settings):
    settings.AI_CHAT_BASE_URL = settings.AI_CHAT_API_TOKEN = ""
    user.is_superuser = True
    user.save()
    client.force_login(user)
    assert client.get(URL).status_code == 404
    assert URL not in client.get("/").content.decode()


def test_requires_login(client, enabled):
    assert client.get(URL).status_code == 302
    assert "/accounts/login/" in client.get(URL).url


def test_examples_are_sent_as_hidden_values(client, user, enabled):
    """送信中はボタンが無効になり、ボタン自身の値は送られない。"""
    client.force_login(user)
    page = client.get(URL).content.decode()
    assert '<input type="hidden" name="question" value="今月やることを教えて">' in page


# -- 参照する機能 --------------------------------------------------------------
def test_tools_never_reach_other_users(user, other_user, plant):
    CareLog.objects.create(
        user=user, bonsai=plant, task_type="watering", performed_at=timezone.now(), notes="秘密"
    )
    toolbox = Toolbox(other_user)
    assert "太郎" not in toolbox.plant_list()
    assert run(toolbox, "search_logs")["件数"] == 0
    assert run(toolbox, "list_todos")["件数"] == 0
    for value in ("P1", "太郎", plant.id):
        assert "error" in run(toolbox, "get_plant", plant=value)
        assert "error" in run(toolbox, "draft_care_log", plants=[value], tasks=["潅水"])


def test_search_logs_filters(user, plant):
    now = timezone.now()
    for days, task in ((1, "watering"), (40, "fertilizing")):
        CareLog.objects.create(
            user=user, bonsai=plant, task_type=task, performed_at=now - timedelta(days=days)
        )
    toolbox = Toolbox(user)
    assert run(toolbox, "search_logs", plant="P1")["件数"] == 2
    assert run(toolbox, "search_logs", task="施肥")["記録"][0]["作業"] == "施肥"
    since = (timezone.localdate() - timedelta(days=7)).isoformat()
    assert run(toolbox, "search_logs", date_from=since)["件数"] == 1


def test_todos_and_species(user, plant):
    toolbox = Toolbox(user)
    todo = run(toolbox, "list_todos")["やること"][0]
    assert todo["盆栽"] == "P1 太郎"
    assert todo["状況"] == "未対応"
    assert "乾いたら水をやる。" in run(toolbox, "get_species", name="黒松")["段落"][-1]


def test_species_is_found_only_by_exact_names(user):
    create_species(slug="umemodoki", name="ウメモドキ", description="実物。")
    create_species(slug="ume", name="梅", scientific_name="Prunus mume", description="花物。")
    create_species(slug="kaede", name="楓", description="葉物。")
    toolbox = Toolbox(user)
    for name in ("ウメ", "うめ", "梅", "ume", "prunus mume"):
        assert run(toolbox, "get_species", name=name)["品種"] == "梅", name
    assert run(toolbox, "get_species", name="もみじ")["品種"] == "楓"


def test_ambiguous_species_returns_candidates(user):
    create_species(slug="goyomatsu", name="五葉松", description="松。")
    create_species(slug="kuromatsu", name="黒松", description="松。")
    create_species(slug="umemodoki", name="ウメモドキ", description="実物。")
    toolbox = Toolbox(user)
    result = run(toolbox, "get_species", name="松")
    assert "近い品種: 五葉松、黒松。" in result["error"]
    # 候補が 1 つだけでも、黙って別の木の説明を返さない
    assert "近い品種: ウメモドキ。" in run(toolbox, "get_species", name="ウメ")["error"]
    assert "一覧にありません" in run(toolbox, "get_species", name="バオバブ")["error"]


def test_advice_in_todos_has_its_title(user):
    for title in ("寒風よけ", "霜よけ"):
        MonthlyAdvice.objects.create(
            month=1, category="防寒", title=title, advice_text="本文。", is_published=True
        )
    todos = run(Toolbox(user), "list_todos", month="2027-01")["やること"]
    assert {todo["内容"] for todo in todos} == {"寒風よけ：本文。", "霜よけ：本文。"}


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("delete_everything", "{}"),
        ("search_logs", "{broken"),
        ("search_logs", "[]"),
        ("search_logs", '{"user": "someone"}'),
        ("search_logs", '{"task": "昼寝"}'),
        ("search_logs", '{"date_from": "きのう"}'),
        ("search_logs", '{"date_from": "2026-02-31"}'),
        ("list_todos", '{"month": "2026-13"}'),
        ("list_todos", '{"month": 5}'),
        ("get_plant", "{}"),
        ("show_passages", '{"numbers": ["N99"]}'),
        ("draft_care_log", '{"plants": ["P1"], "tasks": ["潅水"], "performed_at": "2099-01-01"}'),
        ("draft_care_log", '{"plants": ["P1"], "tasks": ["潅水"], "health_evaluation": 9}'),
        ("draft_care_log", '{"plants": 3, "tasks": ["潅水"]}'),
    ],
)
def test_bad_calls_are_reported_to_the_model(user, plant, name, arguments):
    toolbox = Toolbox(user)
    assert json.loads(toolbox.run(name, arguments))["error"]
    assert toolbox.draft is None


def test_every_tool_has_a_handler(user):
    names = {tool["function"]["name"] for tool in TOOLS}
    assert names == set(Toolbox(user)._handlers)


# -- やり取り -----------------------------------------------------------------
def test_ask_runs_tools_and_returns_answer(user, plant):
    model = FakeModel(call("search_logs", plant="P1"), Reply("記録がありません。"))
    answer = ask(user, [], "最後の水やりは？", model=model)
    assert answer.text == "記録がありません。"
    messages, _ = model.requests[1]
    assert "P1: 太郎（黒松、良好）" in messages[0]["content"]
    assert messages[-1]["role"] == "tool"
    assert messages[-1]["tool_call_id"] == messages[-2]["tool_calls"][0]["id"]


def test_answer_is_cleaned_for_the_screen(user, plant):
    text = "## 結果\n- **P1 太郎**：水やり\n* P1（太郎）\n* P1の様子\n10 - 3 と P9 と SP1 は残す"
    answer = ask(user, [], "？", model=FakeModel(Reply(text)))
    assert answer.text == "結果\n・太郎：水やり\n・太郎\n・太郎の様子\n10 - 3 と P9 と SP1 は残す"


# -- 育て方は原文だけで答える ------------------------------------------------------
@pytest.fixture
def article(user):
    return HelpArticle.objects.create(
        title="ハダニの対策",
        slug="mites",
        body=(
            "はじめの説明。\n\n## 予防\n\n- **葉裏**に水をかける\n- [記事](/x/)を読む\n\n"
            "## 時期\n\n| 月 | 作業 | 理由 |\n|---|---|---|\n| 5 月 | 葉水 | 乾くため |"
        ),
        status=ArticleStatus.PUBLISHED,
        published_at=timezone.now(),
        author=user,
    )


def test_article_is_split_into_plain_passages(article):
    assert [(p.heading, p.text) for p in article_passages(article)] == [
        ("", "はじめの説明。"),
        ("予防", "・葉裏に水をかける\n・記事を読む"),
        ("時期", "・5 月: 作業 葉水、理由 乾くため"),
    ]


def test_care_answer_shows_the_original_text(client, user, plant, article, enabled, fake):
    fake(call("search_articles", query="ハダニ"), call("show_passages", numbers=["N2"]))
    client.force_login(user)
    page = client.post(URL, {"question": "ハダニの対策は？"}, follow=True).content.decode()
    assert "葉裏に水をかける" in page
    assert "はじめの説明" not in page
    assert reverse("articles:detail", args=["mites"]) in page


def test_care_text_written_by_the_model_is_never_shown(user, plant, article):
    """段落を選ばずに自分の文章で答えたら、捨てて選び直させる。"""
    model = FakeModel(
        call("search_articles", query="ハダニ"),
        Reply("牛乳を吹きかけると効きます。"),
        call("show_passages", numbers=["N2"]),
    )
    answer = ask(user, [], "ハダニの対策は？", model=model)
    assert "牛乳" not in answer.text
    assert [passage.heading for passage in answer.passages] == ["予防"]

    for last in (call("show_passages", numbers=[]), Reply("牛乳が効きます。")):
        model = FakeModel(call("search_articles", query="ハダニ"), Reply("牛乳が効きます。"), last)
        answer = ask(user, [], "ハダニの対策は？", model=model)
        assert (answer.text, answer.passages) == (NOT_FOUND, [])


def test_records_are_kept_next_to_passages(user, plant, article):
    model = FakeModel(
        call("list_todos"),
        call("search_articles", query="ハダニ"),
        call(
            "show_passages",
            numbers=["N2"],
            about_records="太郎は潅水が未対応です。\n牛乳を吹きかけると虫が減ります。",
        ),
    )
    answer = ask(user, [], "やることとハダニの対策は？", model=model)
    assert "太郎は潅水が未対応です。" in answer.text
    assert "牛乳" not in answer.text
    assert answer.passages


def test_missing_care_is_told_even_with_records(user, plant, article):
    model = FakeModel(
        call("search_articles", query="ハダニ"),
        call("show_passages", numbers=[], about_records="太郎の記録はありません。"),
    )
    answer = ask(user, [], "最近何をした？種まきは？", model=model)
    assert answer.text == f"太郎の記録はありません。\n\n{CARE_NOT_FOUND}"


def test_unpublished_article_is_not_read(user, article):
    HelpArticle.objects.update(status=ArticleStatus.DRAFT)
    toolbox = Toolbox(user)
    assert run(toolbox, "search_articles", query="ハダニ")["記事"] == []
    assert toolbox.passages == {}


KNOWN = (
    '{"盆栽": "P1 黒松 太郎", "作業": "植え替え", "時期": "3月中旬", '
    '"内容": "新芽が動き出す前に植え替え。2〜4年に一度が目安。"}'
    '{"日時": "2026-12-31 14:39", "作業": "潅水・施肥", "メモ": "葉色は良い"}'
)


@pytest.mark.parametrize(
    "text",
    [
        "太郎の植え替えは3月中旬が目安です。",
        "・太郎: 3月中旬に植え替え（新芽が動き出す前）",
        "最後に施肥したのは、2026年12月31日です。",
        "太郎と花子の両方で、潅水と施肥を同時に済ませています。",
        "今月の標準作業はありません。",
        "そのほかの施肥記録：\n",
        "どの盆栽か教えてください。",
        "倍率は製品ラベルで確かめてください。",
        "こんにちは！盆栽の管理についてお手伝いします。",
    ],
)
def test_sourced_or_harmless_sentences_stay(text):
    assert drop_unsourced(text, KNOWN) == text


@pytest.mark.parametrize(
    "text",
    [
        "毎月液肥を与えるのがおすすめです。",
        "1月は水やりと観察がメインです。",
        "黒松の標準的な作業時期は春で、剪定があります。",
        "直射日光に当ててはいけません。",
        "葉が茶色くなったら、日陰へ移しましょう。",
    ],
)
def test_care_without_a_source_is_removed(text):
    assert drop_unsourced(text, KNOWN) == NOT_FOUND
    mixed = drop_unsourced(f"記録は2件です。\n{text}", KNOWN)
    assert mixed == f"記録は2件です。\n\n{REMOVED_NOTE}"


def test_empty_reply_is_retried_once(user, plant):
    model = FakeModel(Reply(""), Reply("こんにちは。"))
    assert ask(user, [], "こんにちは", model=model).text == "こんにちは。"


def test_claimed_draft_is_really_made(user, plant):
    """下書きを作らずに「作った」と答えたら、機能を必ず呼ぶ形でやり直させる。"""
    claim = Reply("直しました。「記録する」を押してください。")
    made = ask(
        user,
        [],
        "昨日だった",
        model=FakeModel(claim, call("draft_care_log", plants=["P1"], tasks=["潅水"])),
    )
    assert made.draft
    failed = ask(user, [], "昨日だった", model=FakeModel(claim, claim))
    assert failed.draft is None
    assert "下書きを作れませんでした" in failed.text


def test_failed_draft_is_not_forced(user, plant):
    """予定の話を未来の下書きにして断られたあと、今日の作業として作り直させない。"""
    model = FakeModel(
        call("draft_care_log", plants=["P1"], tasks=["剪定"], performed_at="2099-01-01"),
        Reply("「記録する」を押してください。"),
    )
    answer = ask(user, [], "明日剪定しようと思う", model=model)
    assert answer.draft is None
    assert len(model.requests) == 2


def test_question_with_a_record_is_also_answered(user, plant):
    replies = (call("draft_care_log", plants=["P1"], tasks=["潅水"]), Reply("予定はありません。"))
    assert (
        ask(user, [], "水やりした。次は？", model=FakeModel(*replies)).text == "予定はありません。"
    )
    model = FakeModel(*replies)
    assert "下書きを作りました" in ask(user, [], "水やりした", model=model).text
    assert len(model.requests) == 1


def test_calendar_crosses_the_year():
    note = calendar_note(datetime(2026, 12, 31, 15, 0))
    for line in ("明日: 2027-01-01（金）", "来月: 2027-01", "先月: 2026-11"):
        assert line in note
    assert "先週: 2026-12-21 〜 2026-12-27" in note


def test_unsourced_dilution_is_removed():
    text = "うどんこ病ですね。目安は１，０００倍〜2000倍です。ラベルを見てください。"
    cleaned = drop_unsourced_dilution(text, "うどんこ病の薬は？")
    assert "000" not in cleaned
    assert cleaned.startswith("うどんこ病ですね。ラベルを見てください。")
    assert drop_unsourced_dilution(text, "記録: 1000倍、2000倍") == text
    assert drop_unsourced_dilution("実が2倍に増えます。", "") == "実が2倍に増えます。"


def test_unregistered_names_go_to_the_notes(user, plant):
    toolbox = Toolbox(user)
    Pesticide.objects.create(user=user, name="テスト乳剤A")
    Pesticide.objects.create(user=user, name="テスト乳剤B")
    common = {"plants": ["P1"], "tasks": ["消毒"]}
    run(toolbox, "draft_care_log", **common, pesticides=["テスト乳剤A", "謎の薬"], notes="夕方")
    rows = dict(toolbox.draft["rows"])
    assert rows["薬剤"] == "テスト乳剤A"
    assert rows["メモ"] == "夕方\n薬剤: 謎の薬"
    assert "候補" in run(toolbox, "draft_care_log", **common, pesticides=["テスト乳剤"])["error"]


def test_all_plants(user, plant):
    BonsaiPlant.objects.create(user=user, name="花子")
    toolbox = Toolbox(user)
    run(toolbox, "draft_care_log", plants=["all"], tasks=["潅水"], fertilizer_amount="-")
    assert dict(toolbox.draft["rows"])["盆栽"] == "太郎、花子"


def test_ask_stops_when_the_model_keeps_calling_tools(user, plant):
    model = FakeModel(call("list_todos"))
    with pytest.raises(AssistantError):
        ask(user, [], "今月は？", model=model)
    assert len(model.requests) == MAX_ROUNDS
    assert model.requests[-1][1] == []


# -- 画面と記録 ----------------------------------------------------------------
def _draft(client):
    return client.session[SESSION_KEY][-1]["draft"]


def test_draft_is_saved_only_after_confirmation(client, user, plant, enabled, fake):
    fake(call("draft_care_log", plants=["P1"], tasks=["潅水"], notes="たっぷり"), Reply("確認を。"))
    client.force_login(user)
    page = client.post(URL, {"question": "太郎に水やりした"}, follow=True).content.decode()
    assert "記録の下書き（未保存）" in page
    assert CareLog.objects.count() == 0
    assert CareScheduleCompletion.objects.count() == 0

    url = reverse("assistant:draft", args=[_draft(client)["id"]])
    client.post(url, {"complete_todos": "on"})
    log = CareLog.objects.get()
    assert (log.user, log.bonsai, log.task_type, log.notes) == (
        user,
        plant,
        "watering",
        "たっぷり",
    )
    assert CareScheduleCompletion.objects.get().log == log

    client.post(url, {"complete_todos": "on"})  # 二度押し
    assert CareLog.objects.count() == 1


def test_todo_stays_open_when_unchecked(client, user, plant, enabled, fake):
    fake(call("draft_care_log", plants=["P1"], tasks=["潅水"]), Reply("確認を。"))
    client.force_login(user)
    client.post(URL, {"question": "水やりした"})
    client.post(reverse("assistant:draft", args=[_draft(client)["id"]]))
    assert CareLog.objects.count() == 1
    assert CareScheduleCompletion.objects.count() == 0


def test_weekly_schedule_completes_only_the_nearest_day(user, plant):
    """毎週の予定は、実施日に近い 1 回だけが完了になる。済んだ回の隣までは完了にしない。"""
    sched = CareSchedule.objects.create(
        user=user,
        bonsai=plant,
        task_type="watering",
        title="水やり",
        repeat_type="weekly",
        start_date=date(2026, 4, 1),
    )
    CareSchedule.objects.filter(pk=sched.pk).update(
        created_at=timezone.make_aware(datetime(2026, 3, 1))
    )
    fields = {"task_type": ["watering"], "performed_at": "2026-04-09T09:00"}
    for titles in (["太郎: 水やり（8日）"], []):
        draft = build_draft(user, [plant], fields)
        assert draft["todo_titles"] == titles
        save_draft(user, draft, complete_todos=True)
        todos = compose_monthly_todos(user, date(2026, 4, 1))
        assert [t.period_start.day for t in todos if t.is_done] == [8]


def test_several_plants_and_discard(client, user, plant, enabled, fake):
    BonsaiPlant.objects.create(user=user, name="花子")
    fake(call("draft_care_log", plants=["P1", "P2"], tasks=["潅水"]), Reply("確認を。"))
    client.force_login(user)
    client.post(URL, {"question": "全部に水やりした"})
    first = reverse("assistant:draft", args=[_draft(client)["id"]])
    client.post(first, {"action": "discard"})
    client.post(first)
    assert CareLog.objects.count() == 0

    fake(call("draft_care_log", plants=["P1", "P2"], tasks=["潅水"]), Reply("確認を。"))
    client.post(URL, {"question": "やっぱり記録して"})
    client.post(reverse("assistant:draft", args=[_draft(client)["id"]]))
    assert set(CareLog.objects.values_list("bonsai__name", flat=True)) == {"太郎", "花子"}


def test_new_draft_replaces_the_open_one(client, user, plant, enabled, fake):
    client.force_login(user)
    fake(call("draft_care_log", plants=["P1"], tasks=["潅水"]), Reply("確認を。"))
    client.post(URL, {"question": "水やりした"})
    old = _draft(client)["id"]
    model = fake(call("draft_care_log", plants=["P1"], tasks=["施肥"]), Reply("直しました。"))
    client.post(URL, {"question": "やっぱり施肥"})
    assert "未保存: 盆栽=太郎" in model.requests[0][0][0]["content"]
    client.post(reverse("assistant:draft", args=[old]))
    assert CareLog.objects.count() == 0


def test_draft_of_a_deleted_plant_is_not_saved(client, user, plant, enabled, fake):
    fake(call("draft_care_log", plants=["P1"], tasks=["潅水"]), Reply("確認を。"))
    client.force_login(user)
    client.post(URL, {"question": "水やりした"})
    plant.delete()
    page = client.post(reverse("assistant:draft", args=[_draft(client)["id"]]), follow=True)
    assert "記録できませんでした" in page.content.decode()


def test_draft_rejects_other_users_plant(other_user, plant):
    with pytest.raises(DraftError):
        build_draft(
            other_user,
            [plant],
            {"task_type": ["watering"], "performed_at": "2026-01-01T09:00"},
        )


def test_answer_is_escaped(client, user, enabled, fake):
    fake(Reply("<script>alert(1)</script>"))
    client.force_login(user)
    page = client.post(URL, {"question": "こんにちは"}, follow=True).content.decode()
    assert "&lt;script&gt;alert(1)" in page
    client.post(reverse("assistant:clear"))
    assert SESSION_KEY not in client.session


def test_error_keeps_the_question(client, user, enabled, monkeypatch):
    def fail(*args, **kwargs):
        raise DailyLimitReached

    monkeypatch.setattr("apps.assistant.views.ask", fail)
    client.force_login(user)
    page = client.post(URL, {"question": "今月のやることは？"}).content.decode()
    assert "本日の受付は終了しました" in page
    assert 'value="今月のやることは？"' in page


# -- 利用者の限定と同意 -----------------------------------------------------------
def test_only_allowed_users_can_open(client, user, configured):
    client.force_login(user)
    for url in (URL, reverse("assistant:consent")):
        assert client.get(url).status_code == 404
        assert client.post(url, {"question": "こんにちは", "action": "agree"}).status_code == 404
    assert URL not in client.get("/").content.decode()

    user.ai_chat_allowed = True
    user.save()
    assert URL in client.get("/").content.decode()
    assert client.get(URL).status_code == 302  # 同意の画面へ


def test_superuser_is_always_allowed(client, admin_user, configured):
    client.force_login(admin_user)
    assert client.get(reverse("assistant:consent")).status_code == 200


def test_nothing_is_sent_before_consent(client, user, plant, configured, fake):
    model = fake(Reply("答え"))
    user.ai_chat_allowed = True
    user.save()
    client.force_login(user)
    consent = reverse("assistant:consent")
    response = client.post(URL, {"question": "今月は？"})
    assert (response.status_code, response.url) == (302, consent)
    assert model.requests == []

    client.post(consent, {"action": "agree"})
    client.post(URL, {"question": "今月は？"})
    assert len(model.requests) == 1

    client.post(consent, {"action": "withdraw"})
    user.refresh_from_db()
    assert not has_consented(user)
    assert user.ai_consented_at is None
    assert SESSION_KEY not in client.session
    assert client.get(URL).url == consent


def test_new_terms_need_new_consent(client, user, enabled, monkeypatch):
    client.force_login(user)
    assert client.get(URL).status_code == 200
    monkeypatch.setattr("apps.assistant.services.access.CONSENT_VERSION", "2099-01-01")
    assert client.get(URL).url == reverse("assistant:consent")


# -- 回数制限 ----------------------------------------------------------------
def test_daily_questions_per_user(client, user, other_user, enabled, fake, settings):
    settings.AI_CHAT_DAILY_QUESTIONS = 2
    model = fake(Reply("答え", input_tokens=100, output_tokens=10))
    client.force_login(user)
    assert "あと 2 回" in client.get(URL).content.decode()
    for _ in range(2):
        client.post(URL, {"question": "質問"})
    page = client.post(URL, {"question": "三つ目"}).content.decode()
    assert "1 日に質問できるのは 2 回まで" in page
    assert 'value="三つ目"' in page
    assert len(model.requests) == 2
    usage = AssistantUsage.objects.get()
    assert (usage.user, usage.questions, usage.input_tokens, usage.output_tokens) == (
        user,
        2,
        200,
        20,
    )
    assert limits.remaining_questions(other_user) == 2

    AssistantUsage.objects.update(day=limits.quota_day() - timedelta(days=1))
    assert limits.remaining_questions(user) == 2


def test_app_wide_limit(client, user, other_user, enabled, fake, settings):
    settings.AI_CHAT_DAILY_NEURONS = 100
    AssistantUsage.objects.create(user=other_user, day=limits.quota_day(), output_tokens=3000)
    model = fake(Reply("答え"))
    client.force_login(user)
    page = client.post(URL, {"question": "質問"}).content.decode()
    assert "本日の受付は終了しました" in page
    assert model.requests == []
    assert limits.remaining_questions(user) == settings.AI_CHAT_DAILY_QUESTIONS


def test_concurrent_questions_are_limited(client, user, enabled, fake):
    model = fake(Reply("答え"))
    client.force_login(user)
    with limits.question_slot(user), limits.question_slot(user):
        page = client.post(URL, {"question": "質問"}).content.decode()
        assert "ほかの質問に答えています" in page
        assert model.requests == []
    client.post(URL, {"question": "質問"})  # 枠は返されている
    assert len(model.requests) == 1


def test_usage_is_kept_when_the_answer_fails(user, plant, fake):
    fake(Reply("", input_tokens=100, output_tokens=10))
    for _ in range(limits.MAX_CONCURRENT + 1):  # 失敗しても枠は返る
        with pytest.raises(AssistantError, match="空でした"), limits.question_slot(user) as usage:
            ask(user, [], "質問", usage=usage)
    row = AssistantUsage.objects.get()
    assert (row.questions, row.input_tokens, row.output_tokens) == (3, 600, 60)


def test_quota_day_changes_at_nine(monkeypatch):
    for hour, day in ((8, 1), (9, 2)):
        moment = timezone.make_aware(datetime(2027, 1, 2, hour))
        monkeypatch.setattr(limits.timezone, "now", lambda moment=moment: moment)
        assert limits.quota_day().day == day


def test_usage_admin_is_read_only(admin_client, user):
    AssistantUsage.objects.create(user=user, day=limits.quota_day(), questions=3)
    url = reverse("admin:assistant_assistantusage_changelist")
    assert user.display_name in admin_client.get(url).content.decode()
    assert admin_client.get(reverse("admin:assistant_assistantusage_add")).status_code == 403
    assert (
        admin_client.get(reverse("admin:accounts_user_change", args=[user.pk])).status_code == 200
    )


# -- Cloudflare との接続 --------------------------------------------------------
def _complete(monkeypatch, result):
    sent = []

    def fake_urlopen(request, timeout):
        sent.append(request)
        if isinstance(result, Exception):
            raise result
        return io.BytesIO(json.dumps(result).encode())

    monkeypatch.setattr(llm, "urlopen", fake_urlopen)
    model = llm.CloudflareChatModel(
        base_url="https://ai.invalid/v1", token="t", model="m", thinking=False
    )
    return model.complete([{"role": "user", "content": "?"}], TOOLS, timeout=5), sent[0]


@pytest.mark.parametrize("wrapped", [False, True])
def test_reads_openai_shape(monkeypatch, wrapped):
    payload = {
        "choices": [
            {
                "message": {
                    "content": "考え中</think>答え",
                    "tool_calls": [
                        {"id": "x", "function": {"name": "list_todos", "arguments": "{}"}}
                    ],
                }
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3},
    }
    reply, request = _complete(monkeypatch, {"result": payload} if wrapped else payload)
    assert reply == Reply("答え", [ToolCall("x", "list_todos", "{}")], 10, 3)
    assert request.full_url == "https://ai.invalid/v1/chat/completions"
    assert request.get_header("Authorization") == "Bearer t"


@pytest.mark.parametrize(
    ("status", "code", "text"),
    [(429, 3036, "本日の受付"), (429, 3040, "混み合って"), (403, 10000, "接続設定")],
)
def test_error_messages(monkeypatch, status, code, text):
    body = io.BytesIO(json.dumps({"errors": [{"code": code}]}).encode())
    with pytest.raises(AssistantError, match=text):
        _complete(monkeypatch, HTTPError("u", status, "x", {}, body))


@pytest.mark.parametrize("result", [TimeoutError(), {"choices": []}, {}, []])
def test_broken_connection_or_reply(monkeypatch, result):
    with pytest.raises(AssistantError):
        _complete(monkeypatch, result)
