"""AI が呼び出せる機能。

すべて ``Toolbox`` に渡した利用者のデータだけを読む。利用者の指定は引数に無いため、
AI が何を書いても他人のデータには届かない。DB へ書く機能は置かない。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from functools import cached_property
from typing import Any

from django.contrib.auth.models import AbstractBaseUser
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.articles.models import ArticleStatus, HelpArticle
from apps.bonsai.models import BonsaiPlant, BonsaiSpecies, TaskType
from apps.bonsai.readings import find_species
from apps.logs.models import CareLog, Fertilizer, Pesticide, Weather, with_task_type
from apps.schedules.services.todos import Todo, compose_monthly_todos

from .drafts import DraftError, build_draft
from .passages import Passage, article_passages, species_passages

MAX_PLANTS_IN_PROMPT = 100
MAX_LOGS = 20
MAX_TODOS = 60
MAX_PASSAGES = 8

TASK_LABELS = {str(label): value for value, label in TaskType.choices}
WEATHER_LABELS = {str(label): value for value, label in Weather.choices}


class ToolError(Exception):
    """AI に返して、やり直しや聞き返しをさせるエラー。"""


def _tool(
    name: str, description: str, properties: dict[str, Any], required: tuple[str, ...] = ()
) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(required),
            },
        },
    }


_PLANT = {"type": "string", "description": "盆栽の番号（例: P3）"}
_TASK = {"type": "string", "enum": list(TASK_LABELS), "description": "潅水は水やりのこと"}
_DATE = {"type": "string", "description": "YYYY-MM-DD"}

TOOLS = [
    _tool(
        "get_plant",
        "盆栽 1 つの詳しい情報（入手日・健康状態・メモ・最近の作業記録）を調べる。",
        {"plant": _PLANT},
        ("plant",),
    ),
    _tool(
        "search_logs",
        "過去の作業記録を新しい順に調べる。「最後に肥料をあげたのは？」などに使う。",
        {
            "plant": _PLANT,
            "task": _TASK,
            "date_from": _DATE,
            "date_to": _DATE,
            "keyword": {"type": "string", "description": "メモに含まれる言葉"},
        },
    ),
    _tool(
        "list_todos",
        "その月のやること（品種ごとの標準作業と、利用者が登録した予定）を調べる。",
        {
            "month": {"type": "string", "description": "YYYY-MM。省略すると今月"},
            "plant": _PLANT,
        },
    ),
    _tool(
        "get_species",
        "品種の解説と月ごとの標準作業（植え替えや剪定の時期など）を調べる。",
        {"name": {"type": "string", "description": "品種名（例: 黒松）"}},
        ("name",),
    ),
    _tool(
        "search_articles",
        "育て方の記事（病害虫、水やり、植え替えなど）を探して本文を読む。",
        {"query": {"type": "string", "description": "短い言葉を空白で区切る（例: ハダニ 対策）"}},
        ("query",),
    ),
    _tool(
        "show_passages",
        "育て方の質問への答えとして、調べた段落の原文を画面に出す。これを呼ぶと答えは終わる。",
        {
            "numbers": {
                "type": "array",
                "items": {"type": "string"},
                "description": "質問に直接答えている段落の番号だけを 1〜5 個（例: N3）。"
                "答えが書かれた段落が無ければ []",
            },
            "about_records": {
                "type": "string",
                "description": "過去の記録や予定も聞かれたときだけ、その答え。"
                "盆栽・日付・作業を短く書く。育て方や助言は書かない",
            },
        },
        ("numbers",),
    ),
    _tool(
        "draft_care_log",
        "利用者が済ませた作業の記録の下書きを作る。保存はされず、利用者が画面のボタンで確定する。"
        "利用者が言っていない項目は入れない。",
        {
            "plants": {
                "type": "array",
                "items": {"type": "string"},
                "description": '盆栽の番号（例: P1）。複数可。全部なら ["all"]',
            },
            "tasks": {"type": "array", "items": _TASK},
            "performed_at": {
                "type": "string",
                "description": "実施日時 YYYY-MM-DDTHH:MM。時刻が不明なら YYYY-MM-DD。省略すると今",
            },
            "other_task": {"type": "string", "description": "作業が「その他」のときの内容"},
            "weather": {
                "type": "string",
                "enum": [label for label in WEATHER_LABELS if label != "その他"],
                "description": "利用者が天候を言ったときだけ入れる",
            },
            "temperature_c": {"type": "number"},
            "fertilizer": {"type": "string", "description": "肥料名"},
            "fertilizer_amount": {"type": "string"},
            "pesticides": {"type": "array", "items": {"type": "string"}, "description": "薬剤名"},
            "pesticide_dilution": {"type": "string", "description": "希釈倍率（例: 1000倍）"},
            "pest_target": {"type": "string", "description": "対象の病害虫"},
            "health_evaluation": {
                "type": "integer",
                "description": "状態評価 1〜5。利用者が数字で言ったときだけ入れる",
            },
            "notes": {
                "type": "string",
                "description": "盆栽・作業・日時のほかに利用者が伝えたこと（例: 葉色が良い）。無ければ省略",
            },
        },
        ("plants", "tasks"),
    ),
]


class Toolbox:
    """1 回の質問のあいだ使う、利用者専用の道具箱。"""

    def __init__(self, user: AbstractBaseUser) -> None:
        self.user = user
        self.draft: dict[str, Any] | None = None
        self.about_records = ""  # 段落と一緒に出す、記録や予定についての答え
        self.passages: dict[str, Passage] = {}  # 調べた育て方の段落（番号 → 段落）
        self.chosen: list[Passage] | None = None  # 画面に出すと決めた段落
        self._handlers: dict[str, Callable[..., Any]] = {
            "get_plant": self.get_plant,
            "search_logs": self.search_logs,
            "list_todos": self.list_todos,
            "get_species": self.get_species,
            "search_articles": self.search_articles,
            "show_passages": self.show_passages,
            "draft_care_log": self.draft_care_log,
        }

    def run(self, name: str, arguments: str) -> str:
        """AI が指定した機能を実行し、結果を JSON 文字列で返す。例外は出さず AI に伝える。"""
        try:
            handler = self._handlers.get(name)
            if handler is None:
                raise ToolError(f"{name} という機能はありません。")
            try:
                parsed = json.loads(arguments or "{}")
            except ValueError as error:
                raise ToolError("引数が正しい JSON ではありません。") from error
            if not isinstance(parsed, dict):
                raise ToolError("引数はオブジェクトで渡してください。")
            allowed = next(
                tool["function"]["parameters"]["properties"]
                for tool in TOOLS
                if tool["function"]["name"] == name
            )
            # 空の値は「指定なし」と同じに扱う。知らない引数は黙って捨てずに伝える
            given = {
                key: value
                for key, value in parsed.items()
                if value not in (None, "", "-", []) or (key == "numbers" and value == [])
            }
            if unknown := set(given) - set(allowed):
                raise ToolError(f"使えない引数があります: {', '.join(sorted(unknown))}")
            result = handler(**given)
        except (ToolError, DraftError) as error:
            result = {"error": str(error)}
        except (TypeError, ValueError, AttributeError):
            result = {"error": "引数の種類が違うか、必要な引数が足りません。"}
        return json.dumps(result, ensure_ascii=False)

    # -- 盆栽 ---------------------------------------------------------------
    @cached_property
    def plants(self) -> dict[str, BonsaiPlant]:
        """番号（P1, P2, …）→ 盆栽。長い ID を AI に書き写させないための短い番号。"""
        plants = (
            BonsaiPlant.objects.filter(user=self.user)
            .select_related("species")
            .order_by("created_at", "id")
        )
        return {f"P{index}": plant for index, plant in enumerate(plants, start=1)}

    @cached_property
    def _codes(self) -> dict[str, str]:
        return {plant.id: code for code, plant in self.plants.items()}

    def plant_list(self) -> str:
        """指示文に載せる盆栽の一覧。"""
        lines = [
            f"{code}: {plant.name}（{plant.species.name if plant.species else '品種未設定'}、"
            f"{plant.get_health_status_display()}）"
            for code, plant in list(self.plants.items())[:MAX_PLANTS_IN_PROMPT]
        ]
        if len(self.plants) > MAX_PLANTS_IN_PROMPT:
            lines.append(f"（ほか {len(self.plants) - MAX_PLANTS_IN_PROMPT} 鉢は省略）")
        return "\n".join(lines) or "（まだ登録されていません）"

    def hide_codes(self, text: str) -> str:
        """答えに残った番号を消す（「P3 太郎」→「太郎」、「P3」→「太郎」）。"""

        def replace(match: re.Match[str]) -> str:
            plant = self.plants.get(match["code"])
            if plant is None:
                return match[0]
            # 後ろに名前が続いていれば番号だけを消す
            rest = match.string[match.end() :]
            return "" if rest.startswith(plant.name) else plant.name + match["gap"]

        text = re.sub(
            r"(?<![A-Za-z0-9])(?P<code>P\d+)(?![A-Za-z0-9])(?P<gap>[:： ]*)", replace, text
        )
        for plant in self.plants.values():  # 「P3（太郎）」と書いたとき
            text = text.replace(f"{plant.name}（{plant.name}）", plant.name)
        return text

    def _plant(self, code: Any) -> BonsaiPlant:
        key = str(code).strip()
        if plant := self.plants.get(key.upper()):
            return plant
        named = [plant for plant in self.plants.values() if plant.name == key]
        if len(named) == 1:
            return named[0]
        raise ToolError(f"「{key}」に当たる盆栽がありません。一覧の番号で指定してください。")

    def get_plant(self, plant: str) -> dict[str, Any]:
        target = self._plant(plant)
        return {
            "番号": self._codes[target.id],
            "名前": target.name,
            "品種": target.species.name if target.species else None,
            "健康状態": str(target.get_health_status_display()),
            "入手日": target.acquired_at.isoformat() if target.acquired_at else None,
            "タグ": [tag.name for tag in target.tags.all()],
            "メモ": target.notes[:1000],
            "最近の作業記録": self.search_logs(plant=plant)["記録"][:5],
        }

    # -- 作業記録 -------------------------------------------------------------
    def search_logs(
        self,
        plant: str | None = None,
        task: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        keyword: str | None = None,
    ) -> dict[str, Any]:
        logs = (
            CareLog.objects.filter(user=self.user)
            .select_related("bonsai", "fertilizer")
            .prefetch_related("extra_tasks", "pesticides")
            .order_by("-performed_at")
        )
        if plant:
            logs = logs.filter(bonsai=self._plant(plant))
        if task:
            logs = with_task_type(logs, _choice(task, TASK_LABELS, "作業"))
        if date_from:
            logs = logs.filter(performed_at__gte=_day_start(date_from))
        if date_to:
            logs = logs.filter(performed_at__lt=_day_start(date_to) + timedelta(days=1))
        if keyword:
            logs = logs.filter(notes__icontains=keyword)
        total = logs.count()
        return {
            "件数": total,
            "表示": min(total, MAX_LOGS),
            "記録": [self._log(log) for log in logs[:MAX_LOGS]],
        }

    def _log(self, log: CareLog) -> dict[str, Any]:
        row = {
            "日時": f"{timezone.localtime(log.performed_at):%Y-%m-%d %H:%M}",
            "盆栽": f"{self._codes.get(log.bonsai_id, '')} {log.bonsai.name}".strip(),
            "作業": log.task_label,
            "天候": str(log.get_weather_display()) if log.weather else None,
            "肥料": log.fertilizer.name if log.fertilizer else None,
            "肥料の量": log.fertilizer_amount,
            "薬剤": log.pesticide_names,
            "希釈倍率": log.pesticide_dilution,
            "対象の病害虫": log.pest_target,
            "状態評価": log.health_evaluation,
            "メモ": log.notes[:200],
        }
        return {key: value for key, value in row.items() if value}

    # -- やること -------------------------------------------------------------
    def list_todos(self, month: str | None = None, plant: str | None = None) -> dict[str, Any]:
        target = timezone.localdate().replace(day=1)
        if month:
            parsed = parse_date(f"{month}-01")
            if parsed is None:
                raise ToolError("month は YYYY-MM で指定してください。")
            target = parsed
        todos = compose_monthly_todos(self.user, target)
        if plant:
            plant_id = self._plant(plant).id
            todos = [todo for todo in todos if todo.bonsai_id == plant_id]
        shown = todos[:MAX_TODOS]
        omitted = len(todos) - len(shown)
        return {
            "月": f"{target:%Y-%m}",
            "件数": len(todos),
            **(
                {"省略": f"{omitted}件は載せていません。盆栽を指定して調べ直してください。"}
                if omitted
                else {}
            ),
            "やること": [
                {
                    "盆栽": f"{self._codes.get(todo.bonsai_id or '', '')} {todo.bonsai_name}".strip()
                    if todo.bonsai_id
                    else "全体",
                    "作業": todo.task_type_label,
                    "時期": f"{target.month}月{todo.period or '中'}",
                    "状況": todo.status_label,
                    "内容": _todo_text(todo)[:100],
                }
                for todo in shown
            ],
        }

    # -- 育て方 ---------------------------------------------------------------
    def get_species(self, name: str) -> dict[str, Any]:
        species, near = find_species(name)
        if species is None:
            if near:
                raise ToolError(
                    f"「{name}」だけでは品種が決まりません。"
                    f"近い品種: {'、'.join(item.name for item in near)}。"
                    "利用者の言う木に当たるものがあれば、その名前で調べ直してください。"
                    "どれか分からなければ利用者に聞いてください。"
                )
            names = "、".join(BonsaiSpecies.objects.values_list("name", flat=True))
            raise ToolError(f"「{name}」は品種の一覧にありません。ある品種: {names}")
        return {"品種": species.name, "段落": self._number(species_passages(species))}

    def search_articles(self, query: str) -> dict[str, Any]:
        words = query.split()[:5]
        articles = HelpArticle.objects.filter(
            status=ArticleStatus.PUBLISHED, published_at__lte=timezone.now()
        )
        scored = []
        for article in articles:
            score = sum(
                10 * (word in article.title)
                + 5 * (word in article.summary)
                + min(article.body.count(word), 5)
                for word in words
            )
            if score:
                scored.append((score, article))
        scored.sort(key=lambda item: -item[0])
        found = [article for _, article in scored[:2]]
        return {
            "記事": [
                {"題名": article.title, "段落": self._number(article_passages(article))}
                for article in found
            ],
            "ほかの記事の題名": [a.title for a in articles if a not in found][:30],
        }

    def _number(self, passages: list[Passage]) -> list[str]:
        """段落に N1, N2, … の番号を付けて覚え、AI に見せる形にする。"""
        known = {passage: code for code, passage in self.passages.items()}
        lines = []
        for passage in passages:
            code = known.get(passage) or f"N{len(self.passages) + 1}"
            self.passages[code] = passage
            lines.append(f"{code}【{passage.heading}】{passage.text}")
        return lines

    def show_passages(self, numbers: list[str], about_records: str = "") -> dict[str, Any]:
        codes = [str(number).strip().upper() for number in numbers]
        if unknown := [code for code in codes if code not in self.passages]:
            raise ToolError(f"無い番号です: {'、'.join(unknown)}")
        self.about_records = str(about_records)
        # 読みやすいよう、選んだ順ではなく資料の順に並べる
        self.chosen = [p for code, p in self.passages.items() if code in codes][:MAX_PASSAGES]
        return {"結果": "画面に出しました。"}

    # -- 記録の下書き ----------------------------------------------------------
    def draft_care_log(
        self,
        plants: list[str],
        tasks: list[str],
        performed_at: str | None = None,
        other_task: str = "",
        weather: str | None = None,
        temperature_c: float | None = None,
        fertilizer: str | None = None,
        fertilizer_amount: str = "",
        pesticides: list[str] | None = None,
        pesticide_dilution: str = "",
        pest_target: str = "",
        health_evaluation: int | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        codes = [plants] if isinstance(plants, str) else plants
        names = [tasks] if isinstance(tasks, str) else tasks
        if codes == ["all"]:
            codes = list(self.plants)
        chosen = list({plant.id: plant for plant in map(self._plant, codes)}.values())
        fields: dict[str, Any] = {
            "task_type": [_choice(name, TASK_LABELS, "作業") for name in names],
            "task_type_other": other_task,
            "performed_at": _performed_at(performed_at).strftime("%Y-%m-%dT%H:%M"),
            "weather": _choice(weather, WEATHER_LABELS, "天候") if weather else "",
            "temperature_c": "" if temperature_c is None else str(temperature_c),
            "fertilizer_amount": fertilizer_amount,
            "pesticide_dilution": pesticide_dilution,
            "pest_target": pest_target,
            "health_evaluation": health_evaluation or "",
            "notes": notes,
        }
        # 登録の無い肥料・薬剤は選べないので、名前をメモに残す
        unregistered = []
        if fertilizer:
            found = _by_name(Fertilizer.objects.visible_to(self.user), fertilizer, "肥料")
            if found:
                fields["fertilizer"] = found
            else:
                unregistered.append(f"肥料: {fertilizer}")
        items = [pesticides] if isinstance(pesticides, str) else pesticides or []
        registered = Pesticide.objects.visible_to(self.user)
        found_items = {item: _by_name(registered, item, "薬剤") for item in items}
        fields["pesticides"] = [found for found in found_items.values() if found]
        unregistered += [f"薬剤: {item}" for item, found in found_items.items() if not found]
        fields["notes"] = "\n".join([*filter(None, [notes]), *unregistered])
        self.draft = build_draft(self.user, chosen, fields)
        return {
            "結果": "下書きを画面に出しました。まだ保存していません。",
            "下書き": dict(self.draft["rows"]),
        }


def _choice(value: str, labels: dict[str, str], what: str) -> str:
    if value in labels:
        return labels[value]
    if value in labels.values():
        return value
    raise ToolError(f"{what}「{value}」は選べません。選べるもの: {'、'.join(labels)}")


def _todo_text(todo: Todo) -> str:
    """やることの内容。同じ月の助言を見分けられるよう、助言には題名を付ける。"""
    if todo.is_advice:
        return f"{todo.title}：{todo.description}"
    return todo.description or todo.title


def _by_name(queryset: Any, name: str, what: str) -> str | None:
    """名前から登録済みの肥料・薬剤を探す。無ければ ``None``、複数あれば聞き返させる。"""
    items = list(queryset)
    matches = [item for item in items if item.name == name] or [
        item for item in items if name in item.name or item.name in name
    ]
    if len(matches) > 1:
        candidates = "、".join(item.name for item in matches[:30])
        raise ToolError(f"{what}「{name}」に当たるものが複数あります。候補: {candidates}")
    return matches[0].id if matches else None


def _day_start(value: str) -> datetime:
    day = parse_date(value)
    if day is None:
        raise ToolError("日付は YYYY-MM-DD で指定してください。")
    return timezone.make_aware(datetime.combine(day, time.min))


def _performed_at(value: str | None) -> datetime:
    """実施日時。日付だけなら、今日は現在時刻、過去の日は正午とする。"""
    now = timezone.localtime().replace(second=0, microsecond=0)
    if not value:
        return now
    day: date | None = parse_date(value) if len(value) <= 10 else None
    if day is not None:
        if day == now.date():
            return now
        return timezone.make_aware(datetime.combine(day, time(12)))
    moment = parse_datetime(value)
    if moment is None:
        raise ToolError("performed_at は YYYY-MM-DDTHH:MM で指定してください。")
    return timezone.localtime(moment) if timezone.is_aware(moment) else timezone.make_aware(moment)
