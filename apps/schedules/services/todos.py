"""月次 ToDo 合成サービス。

「今月のやること」を 3 ソースから合成する:

1. 品種マスタ由来 (``bonsai.SpeciesTask``)
2. ユーザー個別スケジュール (``CareSchedule``)
3. 月次共通アドバイス (``MonthlyAdvice``)

「見ごろ」（開花・紅葉・実の色付き）は作業ではないので ToDo には含めない。
品種マスタの ``SpeciesViewingSeason``（旬単位の範囲、関東〜九州の平野部基準）を
``compose_viewing_seasons`` がユーザーの地域に合わせて補正して返す。
作業種別が ``observation`` の ``SpeciesTask`` も同じ理由で ToDo から除く。

完了状態は ``CareScheduleCompletion`` に別管理されており、
``(source_type, source_ref, year_month)`` のキーで LEFT JOIN する。

設計判断: docs/技術要件書.md §10、docs/開発前検討事項.md §10.1（A 案）。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.bonsai.models import (
    BonsaiPlant,
    BonsaiSpecies,
    Jun,
    SpeciesTask,
    SpeciesViewingSeason,
)
from apps.bonsai.species_ids import species_task_id
from apps.common.regions import (
    ClimateZone,
    ViewingShift,
    is_viewing_supported,
    viewing_offset,
    zone_for_region,
)

from ..models import (
    CareSchedule,
    CareScheduleCompletion,
    CompletionSourceType,
    CompletionStatus,
    MonthlyAdvice,
    RepeatType,
    TaskType,
)

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractBaseUser

    from apps.logs.models import CareLog


# ---------------------------------------------------------------------------
# Todo dataclass
# ---------------------------------------------------------------------------
@dataclass(slots=True)
class Todo:
    """月次 ToDo の表示用データクラス。

    ビュー層は ``asdict()`` 経由で template にも渡せるよう dataclass を採用。
    """

    source_type: str
    source_ref: str
    bonsai_id: str | None
    bonsai_name: str | None
    species_name: str | None
    task_type: str
    period: str | None
    title: str
    description: str
    completion: dict[str, Any] | None = field(default=None)
    # 期間フィルタ（今週 / カスタム期間）用の目安日。両端を含む。
    period_start: date | None = field(default=None)
    period_end: date | None = field(default=None)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def task_type_label(self) -> str:
        """作業種別の表示名（``TaskType`` に無い値はそのまま返す）。"""
        return task_type_label(self.task_type)

    @property
    def is_done(self) -> bool:
        return _is_done(self)

    @property
    def is_advice(self) -> bool:
        return self.source_type == CompletionSourceType.ADVICE

    @property
    def name(self) -> str:
        """1 件を言い表す名前（読み上げや通知用）。

        助言は題名、繰り返しの予定は同じ月の別の回と区別できるよう日付も付ける。
        """
        if self.is_advice:
            return self.title
        name = f"{self.bonsai_name}の{self.task_type_label}" if self.bonsai_name else self.title
        if self.source_type == CompletionSourceType.SCHEDULE and self.period:
            name += f"（{self.period}）"
        return name

    @property
    def status(self) -> str:
        """作業ステータス（``pending`` / ``in_progress`` / ``done``）。記録が無ければ未対応。"""
        value = self.completion.get("status") if self.completion else None
        return value if value in CompletionStatus.values else CompletionStatus.PENDING.value

    @property
    def status_label(self) -> str:
        return str(CompletionStatus(self.status).label)

    @property
    def completion_month(self) -> date | None:
        """完了状態を記録する月（その ToDo が属する月の 1 日）。"""
        if self.period_start is None:
            return None
        return date(self.period_start.year, self.period_start.month, 1)

    @property
    def key(self) -> str:
        """フォームで ToDo を選ぶためのキー（``種別|参照キー|YYYY-MM``）。"""
        month = self.completion_month
        return f"{self.source_type}|{self.source_ref}|{month:%Y-%m}" if month else ""


class TodoGroupMode:
    """やること一覧のまとめ方。"""

    BONSAI = "bonsai"  # 盆栽ごと（その盆栽に必要な作業を並べる）
    TASK = "task"  # 作業ごと（その作業が必要な盆栽を並べる）

    CHOICES = ((BONSAI, "盆栽ごと"), (TASK, "作業ごと"))
    DEFAULT = BONSAI

    @classmethod
    def normalize(cls, value: str | None) -> str | None:
        """有効な値ならそのまま、そうでなければ ``None`` を返す。"""
        return value if value in (cls.BONSAI, cls.TASK) else None


# 盆栽に紐づかない ToDo（月次アドバイスなど）をまとめるグループの見出し
COMMON_GROUP_LABEL = "全体"


@dataclass(slots=True)
class TodoGroup:
    """やること一覧の 1 グループ（1 鉢ぶん、または 1 作業ぶん）。"""

    key: str
    label: str
    sublabel: str = ""
    # 盆栽ごとのグループで、盆栽詳細へリンクするための ID（「全体」は ``None``）
    bonsai_id: str | None = None
    todos: list[Todo] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.todos)

    @property
    def pending(self) -> int:
        return sum(1 for todo in self.todos if not _is_done(todo))


@dataclass(slots=True)
class ViewingSeason:
    """品種ごとの「見ごろ」1 件分（開花期・紅葉期など）。

    ToDo と違って完了状態を持たない。期間はユーザーの地域に合わせて補正済みの
    旬（``start_index``〜``end_index``、0 = 1 月上旬 … 35 = 12 月下旬）で、
    年をまたぐ場合は ``end_index`` が ``start_index`` より小さくなる。
    ``plants`` はその品種でユーザーが保有している盆栽で、空なら未保有の品種。
    """

    species_id: str
    species_slug: str
    species_name: str
    kind: str
    kind_label: str
    start_index: int
    end_index: int
    period_label: str
    description: str
    plants: list[BonsaiPlant] = field(default_factory=list)

    @property
    def is_owned(self) -> bool:
        return bool(self.plants)


# 品種マスタの作業のうち「見ごろ」扱いで ToDo から除く task_type
VIEWING_TASK_TYPE = TaskType.OBSERVATION.value

# 1 年を 36 旬に分ける（各月の上旬・中旬・下旬）
JUN_PER_YEAR = 36
JUN_LABELS = tuple(str(label) for label in Jun.labels)
VIEWING_KIND_LABELS = {"flower": "花", "foliage": "紅葉", "fruit": "実"}
DEFAULT_VIEWING_KIND_LABEL = "見ごろ"


# ---------------------------------------------------------------------------
# 内部ヘルパー
# ---------------------------------------------------------------------------
def task_type_label(value: str) -> str:
    """作業種別の値を表示名にする。

    月次アドバイスの ``category`` など ``TaskType`` に無い値はそのまま返す。
    """
    try:
        return str(TaskType(value).label)
    except ValueError:
        return value


def _completion_to_dict(c: CareScheduleCompletion) -> dict[str, Any]:
    return {
        "status": c.status,
        "completed_at": c.completed_at,
        "log_id": c.log_id,
    }


def _is_done(todo: Todo) -> bool:
    return todo.completion is not None and todo.completion.get("status") == CompletionStatus.DONE


SPECIES_TASK_REF_PREFIX = "species_task:"
SCHEDULE_REF_PREFIX = "schedule:"

# 助言の分類のうち、作業種別に当たるもの（記録画面の選択や、作業ごとの表示を揃えるため）
_ADVICE_TASK_TYPES = {
    "灌水": TaskType.WATERING.value,
    "潅水": TaskType.WATERING.value,
    "植え替え": TaskType.REPOTTING.value,
    "施肥": TaskType.FERTILIZING.value,
}

# 予定日を先の月まで展開する繰り返し種別（「カスタム」はルールを入力できないので 1 回だけ）
_EXPANDED_REPEAT_TYPES = (
    RepeatType.DAILY,
    RepeatType.WEEKLY,
    RepeatType.MONTHLY,
    RepeatType.YEARLY,
)


# 並び順: 着手済み（処理中）→ 未対応 → 完了
_STATUS_ORDER = {
    CompletionStatus.IN_PROGRESS.value: 0,
    CompletionStatus.PENDING.value: 1,
    CompletionStatus.DONE.value: 2,
}


def _status_rank(todo: Todo) -> int:
    return _STATUS_ORDER[todo.status]


def _species_task_ref(task_id: str, plant_id: str) -> str:
    """品種マスタ由来の ToDo の参照キー。

    同じ品種を複数鉢持っていても鉢ごとに完了を記録できるよう、盆栽 ID まで含める。
    """
    return f"{SPECIES_TASK_REF_PREFIX}{task_id}:{plant_id}"


def _current_species_task_ref(source_ref: str, bonsai: BonsaiPlant | None) -> str:
    """作業を番号で指す旧形式の参照キーを、今の形式に直す。

    旧形式は ``{品種}:{月}:{番号}[:{鉢}]``。更新前から開いたままの画面やブックマークから
    届くことがある。作業が見つからなければ、鉢を補うだけにする。
    """
    parts = source_ref.removeprefix(SPECIES_TASK_REF_PREFIX).split(":")
    if len(parts) not in (3, 4):
        return source_ref
    species_id, month, index = parts[:3]
    plant_id = parts[3] if len(parts) == 4 else (bonsai.id if bonsai is not None else None)
    if plant_id is None:
        return source_ref
    task = SpeciesTask.objects.filter(id=species_task_id(species_id, index)).first()
    if task is not None and str(task.month) == month:
        return _species_task_ref(task.id, plant_id)
    return f"{SPECIES_TASK_REF_PREFIX}{species_id}:{month}:{index}:{plant_id}"


def _species_task_plant_id(source_ref: str) -> str | None:
    """品種マスタ由来の参照キーから盆栽 ID を取り出す（含まれなければ ``None``）。"""
    parts = source_ref.removeprefix(SPECIES_TASK_REF_PREFIX).split(":")
    return parts[-1] if len(parts) in (2, 4) else None


def _schedule_ref(schedule_id: str, due: date | None = None) -> str:
    """個別スケジュールの参照キー。同じ月に何度もある「毎週」は、日付で回を区別する。"""
    ref = f"{SCHEDULE_REF_PREFIX}{schedule_id}"
    return f"{ref}:{due.isoformat()}" if due else ref


def _advice_ref(advice_id: str) -> str:
    return f"advice:{advice_id}"


def _month_bounds(year_month: date) -> tuple[date, date]:
    """当月の初日と末日（両端を含む）を返す。"""
    first = date(year_month.year, year_month.month, 1)
    if first.month == 12:
        next_first = date(first.year + 1, 1, 1)
    else:
        next_first = date(first.year, first.month + 1, 1)
    return first, next_first - timedelta(days=1)


def _period_range(year_month: date, period: str | None) -> tuple[date, date]:
    """「上旬 / 中旬 / 下旬」を日付範囲（両端含む）に変換する。

    未指定・不明な値は当月全体として扱う。
    """
    first, last = _month_bounds(year_month)
    if period and "上旬" in period:
        return first, first.replace(day=10)
    if period and "中旬" in period:
        return first.replace(day=11), first.replace(day=20)
    if period and "下旬" in period:
        return first.replace(day=21), last
    return first, last


def _repeat_dates(origin: date, repeat_type: str, first: date, last: date) -> list[date]:
    """``origin`` から繰り返す予定日のうち、その月（``first``〜``last``）のものを返す。

    毎月は同じ日（無い月は月末）、毎年は同じ月日（2/29 は平年なら 2/28）。
    毎日は件数が増えすぎるので、月 1 件（月初か ``origin`` の遅いほう）にまとめる。
    """
    if origin > last:
        return []
    if repeat_type == RepeatType.DAILY:
        return [max(origin, first)]
    if repeat_type == RepeatType.WEEKLY:
        # 月初以降で最初の、origin と同じ曜日
        start = max(origin, first + timedelta(days=(origin - first).days % 7))
        return [start + timedelta(days=days) for days in range(0, (last - start).days + 1, 7)]
    if repeat_type == RepeatType.MONTHLY or (
        repeat_type == RepeatType.YEARLY and origin.month == first.month
    ):
        return [first.replace(day=min(origin.day, last.day))]
    return [origin] if origin >= first else []


def next_schedule_date(sched: CareSchedule, today: date) -> date:
    """個別スケジュールの次の予定日。繰り返しは、``today`` 以降で最初の回を返す。"""
    origin = sched.next_run_at or sched.start_date
    if sched.repeat_type not in _EXPANDED_REPEAT_TYPES or origin >= today:
        return origin
    if sched.repeat_type == RepeatType.DAILY:
        return today
    month = today.replace(day=1)
    while True:  # 毎年でも 13 か月以内に見つかる
        for due in _repeat_dates(origin, sched.repeat_type, *_month_bounds(month)):
            if due >= today:
                return due
        month = _next_month(month)


@transaction.atomic
def move_schedule_origin(sched: CareSchedule, old: date) -> None:
    """「毎週」の起点が ``old`` から変わったとき、完了の記録を元の回に付けたままにする。

    起点の回だけは日付の無いキーで記録するため、起点が動くと別の回を指してしまう。
    """
    new = sched.next_run_at or sched.start_date
    if sched.repeat_type != RepeatType.WEEKLY or new == old:
        return
    plain = _schedule_ref(sched.id)
    for day, before, after in (
        (old, plain, _schedule_ref(sched.id, old)),
        (new, _schedule_ref(sched.id, new), plain),
    ):
        records = CareScheduleCompletion.objects.filter(
            user=sched.user,
            source_type=CompletionSourceType.SCHEDULE,
            year_month=day.replace(day=1),
        )
        if not records.filter(source_ref=after).exists():
            records.filter(source_ref=before).update(source_ref=after)


def nearest_occurrences(todos: list[Todo], day: date) -> list[Todo]:
    """同じ予定の回が複数あるとき、``day`` にいちばん近い 1 件だけを残す。"""
    nearest: dict[str, Todo] = {}
    for todo in todos:
        ref = todo.source_ref
        if todo.source_type == CompletionSourceType.SCHEDULE:
            ref = ref.removeprefix(SCHEDULE_REF_PREFIX).split(":")[0]
        key = f"{todo.source_type}:{ref}"
        known = nearest.get(key)
        if known is None or _distance(todo, day) < _distance(known, day):
            nearest[key] = todo
    return list(nearest.values())


def _distance(todo: Todo, day: date) -> int:
    return abs(((todo.period_start or day) - day).days)


def _schedule_todos(sched: CareSchedule, first: date, last: date) -> list[Todo]:
    """個別スケジュール 1 件の、その月（``first``〜``last``）の ToDo。

    起点（次回予定日、無ければ開始日）より前と、登録した日より前の回は出さない。
    過去の日付で登録した繰り返しが、過去の月の「やり残し」として並ぶのを防ぐため。
    起点の回だけは、登録より前でもその月に出す。
    """
    origin = sched.next_run_at or sched.start_date
    created = timezone.localdate(sched.created_at)
    repeat_type = sched.repeat_type
    plant = sched.bonsai
    species = plant.species if plant else None

    todos = []
    for due in _repeat_dates(origin, repeat_type, first, last):
        end = due
        period = f"{due.day}日" if repeat_type in _EXPANDED_REPEAT_TYPES else None
        if repeat_type == RepeatType.DAILY:
            end, period = last, "毎日"
            if due != origin:
                due = max(due, created)
        if due != origin and not created <= due <= last:
            continue
        # 起点の回は、繰り返しに対応する前の完了記録と同じキーのままにする
        by_date = repeat_type == RepeatType.WEEKLY and due != origin
        todos.append(
            Todo(
                source_type=CompletionSourceType.SCHEDULE,
                source_ref=_schedule_ref(sched.id, due if by_date else None),
                bonsai_id=plant.id if plant else None,
                bonsai_name=plant.name if plant else None,
                species_name=species.name if species else None,
                task_type=sched.task_type,
                period=period,
                title=sched.title or sched.get_task_type_display(),
                description=sched.notes,
                period_start=due,
                period_end=end,
            )
        )
    return todos


# ---------------------------------------------------------------------------
# 公開 API
# ---------------------------------------------------------------------------
@dataclass(slots=True)
class _TodoSources:
    """ToDo の合成に使うデータ。複数の月を続けて合成するときに 1 回だけ読み込む。"""

    plants: list[BonsaiPlant]
    schedules: list[CareSchedule]
    advices: list[MonthlyAdvice]
    completions: list[CareScheduleCompletion]


def _next_month(month_start: date) -> date:
    if month_start.month == 12:
        return date(month_start.year + 1, 1, 1)
    return date(month_start.year, month_start.month + 1, 1)


def _load_todo_sources(user: AbstractBaseUser, first: date, last: date) -> _TodoSources:
    """``first``〜``last``（どちらも月の 1 日。両端含む）の合成に必要なデータを読み込む。"""
    end = _next_month(last)
    return _TodoSources(
        plants=list(
            BonsaiPlant.objects.filter(user=user)
            .select_related("species")
            .prefetch_related("species__tasks")
        ),
        schedules=list(
            CareSchedule.objects.filter(user=user, is_active=True)
            .filter(
                Q(next_run_at__gte=first, next_run_at__lt=end)
                | Q(next_run_at__isnull=True, start_date__gte=first, start_date__lt=end)
                # 繰り返しは、起点が期間より前でも期間内に回がある
                | Q(repeat_type__in=_EXPANDED_REPEAT_TYPES, next_run_at__lt=end)
                | Q(
                    repeat_type__in=_EXPANDED_REPEAT_TYPES,
                    next_run_at__isnull=True,
                    start_date__lt=end,
                )
            )
            .select_related("bonsai", "bonsai__species")
        ),
        advices=list(MonthlyAdvice.objects.filter(is_published=True)),
        completions=list(
            CareScheduleCompletion.objects.filter(
                user=user, year_month__gte=first, year_month__lte=last
            )
        ),
    )


def compose_monthly_todos(
    user: AbstractBaseUser, year_month: date, *, sources: _TodoSources | None = None
) -> list[Todo]:
    """指定ユーザー・指定月の ToDo を 3 ソースから合成する。

    :param user: 対象ユーザー
    :param year_month: 対象月の 1 日 (例 ``date(2026, 4, 1)``)。caller 側で必ず
        日付を 1 日に正規化して渡す前提だが、本関数内でも防御的に当月の 1 日へ
        丸める。
    :param sources: 読み込み済みのデータ。省略時は対象月の分を読み込む。
    :return: ``Todo`` のリスト（処理中 → 未対応 → 完了 の順、その中は時期の早い順）。
    """

    # 日付が 1 日でなくても当月の 1 日に揃えて以降の処理を一貫させる
    year_month = date(year_month.year, year_month.month, 1)
    month = year_month.month
    todos: list[Todo] = []
    if sources is None:
        sources = _load_todo_sources(user, year_month, year_month)

    # ------------------------------------------------------------------
    # ① 品種マスタ由来の仮想タスク
    # ------------------------------------------------------------------
    for plant in sources.plants:
        species = plant.species
        if species is None:
            continue
        for task in species.tasks.all():
            # 見ごろは作業ではないので ToDo に含めない（compose_viewing_seasons が返す）
            if task.month != month or task.task_type == VIEWING_TASK_TYPE:
                continue

            period = task.get_period_display() or None
            task_start, task_end = _period_range(year_month, period)
            todos.append(
                Todo(
                    source_type=CompletionSourceType.SPECIES_TASK,
                    source_ref=_species_task_ref(task.id, plant.id),
                    bonsai_id=plant.id,
                    bonsai_name=plant.name,
                    species_name=species.name,
                    task_type=task.task_type,
                    period=period,
                    title=task.description[:40] or f"{species.name} の {task.task_type}",
                    description=task.description,
                    period_start=task_start,
                    period_end=task_end,
                )
            )

    # ------------------------------------------------------------------
    # ② ユーザー個別スケジュール（繰り返しは当月の回に展開する）
    # ------------------------------------------------------------------
    month_first, month_last = _month_bounds(year_month)
    for sched in sources.schedules:
        todos.extend(_schedule_todos(sched, month_first, month_last))

    # ------------------------------------------------------------------
    # ③ 月次共通アドバイス
    # ------------------------------------------------------------------
    for advice in sources.advices:
        if advice.month != month:
            continue
        todos.append(
            Todo(
                source_type=CompletionSourceType.ADVICE,
                source_ref=_advice_ref(advice.id),
                bonsai_id=None,
                bonsai_name=None,
                species_name=None,
                task_type=_ADVICE_TASK_TYPES.get(advice.category, advice.category) or "other",
                period=None,
                title=advice.title,
                description=advice.advice_text,
                period_start=month_first,
                period_end=month_last,
            )
        )

    # ------------------------------------------------------------------
    # 完了状態を ToDo に結び付ける
    # ------------------------------------------------------------------
    completion_map: dict[tuple[str, str], CareScheduleCompletion] = {
        (c.source_type, c.source_ref): c for c in sources.completions if c.year_month == year_month
    }
    for todo in todos:
        completion = completion_map.get((todo.source_type, todo.source_ref))
        if completion is not None:
            todo.completion = _completion_to_dict(completion)

    # ------------------------------------------------------------------
    # ソート: 処理中 → 未対応 → 完了、時期の早い順（終わりの日で比べる）、盆栽ありが先
    # ------------------------------------------------------------------
    todos.sort(
        key=lambda t: (
            _status_rank(t),
            t.period_end or date.max,
            t.bonsai_id is None,
            (t.bonsai_name or ""),
            t.task_type,
            t.title,
        )
    )
    return todos


def get_todo_completion_status(
    user: AbstractBaseUser,
    source_type: str,
    source_ref: str,
    year_month: date,
) -> CareScheduleCompletion | None:
    """指定 ToDo の完了レコードを 1 件返す（無ければ ``None``）。"""

    month_start = date(year_month.year, year_month.month, 1)
    return CareScheduleCompletion.objects.filter(
        user=user,
        source_type=source_type,
        source_ref=source_ref,
        year_month=month_start,
    ).first()


def _resolve_completion_target(
    user: AbstractBaseUser,
    source_type: str,
    source_ref: str,
    bonsai: BonsaiPlant | None,
) -> tuple[str, BonsaiPlant | None]:
    """完了レコードの参照キーと対象盆栽を確定する。"""
    # bonsai が未指定で source_type=schedule のときは、schedule.bonsai を埋める
    # source_ref は "schedule:{schedule_id}" か "schedule:{schedule_id}:{日付}" 形式
    if (
        bonsai is None
        and source_type == CompletionSourceType.SCHEDULE
        and source_ref.startswith(SCHEDULE_REF_PREFIX)
    ):
        schedule_id = source_ref.removeprefix(SCHEDULE_REF_PREFIX).split(":")[0]
        sched = (
            CareSchedule.objects.filter(id=schedule_id, user=user).select_related("bonsai").first()
        )
        if sched is not None:
            bonsai = sched.bonsai

    if source_type == CompletionSourceType.SPECIES_TASK and source_ref.startswith(
        SPECIES_TASK_REF_PREFIX
    ):
        source_ref = _current_species_task_ref(source_ref, bonsai)
        plant_id = _species_task_plant_id(source_ref)
        if bonsai is None and plant_id is not None:
            bonsai = BonsaiPlant.objects.filter(id=plant_id, user=user).first()
    return source_ref, bonsai


def mark_todo_done(
    user: AbstractBaseUser,
    source_type: str,
    source_ref: str,
    year_month: date,
    *,
    log: CareLog | None = None,
    bonsai: BonsaiPlant | None = None,
    status: str = CompletionStatus.DONE,
) -> CareScheduleCompletion:
    """ToDo を「完了」（または指定したステータス）としてマークする。

    作業ログの保存時に呼ぶ。ログを伴わないステータス変更は ``set_todo_status`` を使う。

    :param log: ケアログから完了マークを行う場合の参照ログ
    :param bonsai: 対象盆栽。省略しても species_task / schedule は参照キーから補う
    :param status: ``pending`` / ``in_progress`` / ``done``
    """

    month_start = date(year_month.year, year_month.month, 1)
    source_ref, bonsai = _resolve_completion_target(user, source_type, source_ref, bonsai)

    defaults: dict[str, Any] = {
        "status": status,
        "completed_at": timezone.now(),
        "log": log,
        "bonsai": bonsai,
    }
    completion, _created = CareScheduleCompletion.objects.update_or_create(
        user=user,
        source_type=source_type,
        source_ref=source_ref,
        year_month=month_start,
        defaults=defaults,
    )
    return completion


def set_todo_status(
    user: AbstractBaseUser,
    source_type: str,
    source_ref: str,
    year_month: date,
    status: str,
    *,
    bonsai: BonsaiPlant | None = None,
) -> CareScheduleCompletion:
    """ToDo の作業ステータス（未対応 / 処理中 / 完了）だけを変える。

    作業ログとの紐づけは変えない（完了を未対応へ戻しても、記録したログは残る）。
    """
    if status not in CompletionStatus.values:
        raise ValueError(f"unknown status: {status}")

    month_start = date(year_month.year, year_month.month, 1)
    source_ref, bonsai = _resolve_completion_target(user, source_type, source_ref, bonsai)

    defaults: dict[str, Any] = {"status": status, "completed_at": timezone.now()}
    completion, _created = CareScheduleCompletion.objects.update_or_create(
        user=user,
        source_type=source_type,
        source_ref=source_ref,
        year_month=month_start,
        defaults=defaults,
    )
    if bonsai is not None and completion.bonsai_id is None:
        completion.bonsai = bonsai
        completion.save(update_fields=["bonsai"])
    return completion


# ---------------------------------------------------------------------------
# 月次サマリー / 年間ビュー
# ---------------------------------------------------------------------------
@dataclass(slots=True)
class MonthlySummary:
    """1 か月分の ToDo 集計（年間スケジュール・月末レビューで共用）。"""

    year_month: date
    total: int
    done: int
    task_type_counts: dict[str, int]
    todos: list[Todo]

    @property
    def pending(self) -> int:
        return self.total - self.done

    @property
    def task_type_breakdown(self) -> list[tuple[str, int]]:
        """(作業種別ラベル, 件数) を件数の多い順に返す。

        月次アドバイスの ``category`` など ``TaskType`` に無い値は
        そのまま値を表示する。
        """
        merged: dict[str, int] = {}
        for task_type, count in self.task_type_counts.items():
            label = task_type_label(task_type)
            # 生値が違っても同じラベルになるもの（例: "repotting" と "植え替え"）は合算する
            merged[label] = merged.get(label, 0) + count
        breakdown = list(merged.items())
        breakdown.sort(key=lambda item: (-item[1], item[0]))
        return breakdown

    @property
    def completion_rate(self) -> int:
        """完了率（0〜100 の整数）。ToDo が 0 件なら 0 を返す。"""
        if self.total == 0:
            return 0
        return round(self.done * 100 / self.total)


def summarize_monthly_todos(
    user: AbstractBaseUser,
    year_month: date,
    *,
    todos: list[Todo] | None = None,
) -> MonthlySummary:
    """指定月の ToDo を集計する。

    :param todos: 既に合成済みの ToDo。省略時は ``compose_monthly_todos`` を呼ぶ。
    """
    year_month = date(year_month.year, year_month.month, 1)
    if todos is None:
        todos = compose_monthly_todos(user, year_month)

    task_type_counts: dict[str, int] = {}
    done = 0
    for todo in todos:
        task_type_counts[todo.task_type] = task_type_counts.get(todo.task_type, 0) + 1
        if _is_done(todo):
            done += 1

    return MonthlySummary(
        year_month=year_month,
        total=len(todos),
        done=done,
        task_type_counts=task_type_counts,
        todos=todos,
    )


def compose_yearly_summaries(user: AbstractBaseUser, year: int) -> list[MonthlySummary]:
    """1〜12 月の月次サマリーを返す（年間スケジュール用）。"""
    months = [date(year, month, 1) for month in range(1, 13)]
    sources = _load_todo_sources(user, months[0], months[-1])
    return [
        summarize_monthly_todos(
            user, month, todos=compose_monthly_todos(user, month, sources=sources)
        )
        for month in months
    ]


# ---------------------------------------------------------------------------
# グループ化（盆栽ごと / 作業ごと）
# ---------------------------------------------------------------------------
def group_todos(todos: list[Todo], mode: str = TodoGroupMode.DEFAULT) -> list[TodoGroup]:
    """ToDo を盆栽ごと、または作業ごとにまとめる。

    - 盆栽ごと: 盆栽名の順。盆栽に紐づかないもの（月次アドバイスなど）は
      「全体」として末尾に置く。グループ内は時期 → 作業種別の順。
    - 作業ごと: ``TaskType`` の定義順（未定義の種別は末尾）。同じ表示名になる
      種別は 1 グループにまとめる。グループ内は盆栽名の順で「全体」が末尾。

    どちらもグループ内は 処理中 → 未対応 → 完了 の順に並べる。
    """
    type_order = {str(TaskType(value).label): index for index, value in enumerate(TaskType.values)}
    groups: dict[str, TodoGroup] = {}

    if mode == TodoGroupMode.TASK:
        for todo in todos:
            label = todo.task_type_label
            group = groups.get(label)
            if group is None:
                group = groups[label] = TodoGroup(key=todo.task_type, label=label)
            group.todos.append(todo)
        for group in groups.values():
            group.todos.sort(
                key=lambda t: (
                    _status_rank(t),
                    t.bonsai_id is None,
                    t.bonsai_name or "",
                    t.period_start or date.max,
                    t.title,
                )
            )
        return sorted(
            groups.values(),
            key=lambda g: (type_order.get(g.label, len(type_order)), g.label),
        )

    for todo in todos:
        key = todo.bonsai_id or ""
        group = groups.get(key)
        if group is None:
            group = groups[key] = TodoGroup(
                key=key,
                label=todo.bonsai_name or COMMON_GROUP_LABEL,
                sublabel=todo.species_name or "",
                bonsai_id=todo.bonsai_id,
            )
        group.todos.append(todo)
    for group in groups.values():
        group.todos.sort(
            key=lambda t: (
                _status_rank(t),
                t.period_start or date.max,
                type_order.get(t.task_type_label, len(type_order)),
                t.title,
            )
        )
    return sorted(groups.values(), key=lambda g: (g.bonsai_id is None, g.label, g.key))


# ---------------------------------------------------------------------------
# 期間指定（今週 / カスタム期間）
# ---------------------------------------------------------------------------
def compose_todos_for_range(
    user: AbstractBaseUser,
    start: date,
    end: date,
) -> list[Todo]:
    """``start``〜``end``（両端含む）に重なる ToDo を返す。

    ToDo の合成単位は月なので、期間がまたぐ各月を合成してから
    ``period_start``/``period_end`` との重なりで絞り込む。
    留守番・短期確認のユースケース（docs/サイトマップ.md §11 P3）向け。
    """
    if end < start:
        start, end = end, start

    todos: list[Todo] = []
    cursor = date(start.year, start.month, 1)
    last_month = date(end.year, end.month, 1)
    sources = _load_todo_sources(user, cursor, last_month)
    while cursor <= last_month:
        todos.extend(compose_monthly_todos(user, cursor, sources=sources))
        cursor = _next_month(cursor)

    def overlaps(todo: Todo) -> bool:
        todo_start = todo.period_start
        todo_end = todo.period_end or todo_start
        if todo_start is None or todo_end is None:
            # 期間が判定できないものは落とさず残す
            return True
        return todo_start <= end and todo_end >= start

    filtered = [todo for todo in todos if overlaps(todo)]
    if start.replace(day=1) != last_month:
        # 月をまたぐ期間では、日だけではどの月の回か分からない
        for todo in filtered:
            if todo.source_type == CompletionSourceType.SCHEDULE and todo.period:
                assert todo.period_start is not None
                separator = "・" if todo.period == "毎日" else ""
                todo.period = f"{todo.period_start.month}月{separator}{todo.period}"
    filtered.sort(
        key=lambda t: (
            _status_rank(t),
            t.period_start or date.max,
            (t.bonsai_name or ""),
            t.task_type,
        )
    )
    return filtered


def current_week_range(today: date) -> tuple[date, date]:
    """``today`` を含む週（月曜〜日曜）の範囲を返す。"""
    monday = today - timedelta(days=today.weekday())
    return monday, monday + timedelta(days=6)


# ---------------------------------------------------------------------------
# 見ごろ（開花・紅葉・実の色付きなど）
# ---------------------------------------------------------------------------
def _jun_index(month: int, period: int) -> int:
    """月（1〜12）と旬（``Jun``）を 0〜35 の通し番号にする。"""
    return (month - 1) * 3 + period - 1


def _jun_label(index: int) -> str:
    return f"{index // 3 + 1}月{JUN_LABELS[index % 3]}"


def format_jun_range(start_index: int, end_index: int) -> str:
    """旬の範囲を「1月下旬〜3月上旬」の形にする（1 旬だけなら「4月中旬」）。"""
    if start_index == end_index:
        return _jun_label(start_index)
    return f"{_jun_label(start_index)}〜{_jun_label(end_index)}"


def _default_shift(kind: str) -> str:
    """shift 省略時の型。花は寒い地域ほど遅く、紅葉・実は早い。"""
    return ViewingShift.SPRING if kind == "flower" else ViewingShift.AUTUMN


def shifted_viewing_range(
    season: SpeciesViewingSeason,
    zone: ClimateZone = ClimateZone.STANDARD,
    adjust: int = 0,
) -> tuple[int, int]:
    """品種の見ごろ 1 件を、気候区分に合わせてずらした旬の範囲にする。

    :return: ``(start_index, end_index)``。年をまたぐと end < start になる。
    """
    start = _jun_index(season.start_month, season.start_period)
    end = _jun_index(season.end_month, season.end_period)
    length = (end - start) % JUN_PER_YEAR
    shift = season.shift or _default_shift(season.kind)
    shifted_start = (start + viewing_offset(zone, shift, adjust)) % JUN_PER_YEAR
    return shifted_start, (shifted_start + length) % JUN_PER_YEAR


def compose_viewing_seasons(
    user: AbstractBaseUser,
    year_month: date,
    *,
    owned_only: bool = True,
) -> list[ViewingSeason]:
    """指定月に見ごろを迎える品種を返す。

    品種マスタの基準値（関東〜九州の平野部）を、ユーザーの地域
    （``User.region`` / ``User.climate_adjust``）の気候区分に合わせて旬単位で
    ずらしてから、指定月と重なるものを選ぶ。沖縄は本州基準のずらしでは
    表せないため空を返す。

    :param owned_only: ``True`` ならユーザーが保有している品種だけ、
        ``False`` なら品種マスタ全体（保有分を先頭に並べる）。
    :return: 保有 → 未保有、月内で早く始まる順、品種名の順。
    """
    zone = zone_for_region(getattr(user, "region", ""))
    if not is_viewing_supported(zone):
        return []
    adjust = int(getattr(user, "climate_adjust", 0) or 0)
    month_first = (year_month.month - 1) * 3

    plants_by_species: dict[str, list[BonsaiPlant]] = {}
    for plant in BonsaiPlant.objects.filter(user=user, species__isnull=False).order_by("name"):
        if plant.species_id is not None:
            plants_by_species.setdefault(plant.species_id, []).append(plant)

    if owned_only:
        species_qs = BonsaiSpecies.objects.filter(id__in=plants_by_species.keys())
    else:
        species_qs = BonsaiSpecies.objects.all()

    found: list[tuple[int, ViewingSeason]] = []
    for species in species_qs.prefetch_related("viewings"):
        for entry in species.viewings.all():
            start, end = shifted_viewing_range(entry, zone, adjust)
            length = (end - start) % JUN_PER_YEAR
            # 当月の上旬・中旬・下旬のうち、見ごろに入る最初の旬（無ければ対象外）
            in_month = [
                position
                for position in range(3)
                if (month_first + position - start) % JUN_PER_YEAR <= length
            ]
            if not in_month:
                continue
            kind = entry.kind
            found.append(
                (
                    in_month[0],
                    ViewingSeason(
                        species_id=species.id,
                        species_slug=species.slug,
                        species_name=species.name,
                        kind=kind,
                        kind_label=VIEWING_KIND_LABELS.get(kind, DEFAULT_VIEWING_KIND_LABEL),
                        start_index=start,
                        end_index=end,
                        period_label=format_jun_range(start, end),
                        description=entry.description,
                        plants=plants_by_species.get(species.id, []),
                    ),
                )
            )

    found.sort(key=lambda item: (not item[1].is_owned, item[0], item[1].species_name))
    return [season for _position, season in found]


# ---------------------------------------------------------------------------
# 見ごろカレンダー（年間の帯グラフ）
# ---------------------------------------------------------------------------
# 帯を描く順（花 → 実 → 紅葉）。ここに無い種別は末尾に置く
VIEWING_KIND_ORDER = ("flower", "fruit", "foliage")


def _kind_rank(kind: str) -> int:
    return VIEWING_KIND_ORDER.index(kind) if kind in VIEWING_KIND_ORDER else len(VIEWING_KIND_ORDER)


@dataclass(slots=True)
class ViewingBar:
    """見ごろ 1 件ぶんの帯。期間は地域補正済みの旬（0〜35）。"""

    kind: str
    kind_label: str
    start_index: int
    end_index: int
    period_label: str
    description: str

    @property
    def length(self) -> int:
        """始まりの旬から終わりの旬までの差（1 旬だけなら 0）。"""
        return (self.end_index - self.start_index) % JUN_PER_YEAR

    @property
    def months(self) -> set[int]:
        """見ごろにかかる月（1〜12）。"""
        return {
            ((self.start_index + step) % JUN_PER_YEAR) // 3 + 1 for step in range(self.length + 1)
        }

    @property
    def segments(self) -> list[tuple[int, int]]:
        """36 列グリッドに描く区間 ``(開始列(1 始まり), 列数)``。

        年をまたぐ見ごろは「年末まで」と「年始から」の 2 区間に分ける。
        """
        cells = self.length + 1
        to_year_end = JUN_PER_YEAR - self.start_index
        if cells <= to_year_end:
            return [(self.start_index + 1, cells)]
        return [(self.start_index + 1, to_year_end), (1, cells - to_year_end)]


@dataclass(slots=True)
class ViewingTrack:
    """同じ種別（花 / 実 / 紅葉）の帯を 1 段にまとめたもの。"""

    kind: str
    kind_label: str
    segments: list[tuple[int, int]]


@dataclass(slots=True)
class ViewingCalendarRow:
    """見ごろカレンダーの 1 行（保有している盆栽 1 鉢、または未保有の品種）。"""

    label: str
    species_name: str
    species_slug: str
    bonsai_id: str | None
    bars: list[ViewingBar] = field(default_factory=list)

    @property
    def is_owned(self) -> bool:
        return self.bonsai_id is not None

    @property
    def tracks(self) -> list[ViewingTrack]:
        tracks: dict[str, ViewingTrack] = {}
        for bar in self.bars:
            track = tracks.get(bar.kind)
            if track is None:
                track = tracks[bar.kind] = ViewingTrack(bar.kind, bar.kind_label, [])
            track.segments.extend(bar.segments)
        return list(tracks.values())


def species_viewing_bars(
    species: BonsaiSpecies,
    zone: ClimateZone = ClimateZone.STANDARD,
    adjust: int = 0,
) -> list[ViewingBar]:
    """品種の見ごろを、気候区分に合わせてずらした 1 年ぶんの帯にする。

    花 → 実 → 紅葉、同じ種別なら早く始まる順。
    """
    bars: list[ViewingBar] = []
    for entry in species.viewings.all():
        start, end = shifted_viewing_range(entry, zone, adjust)
        kind = entry.kind
        bars.append(
            ViewingBar(
                kind=kind,
                kind_label=VIEWING_KIND_LABELS.get(kind, DEFAULT_VIEWING_KIND_LABEL),
                start_index=start,
                end_index=end,
                period_label=format_jun_range(start, end),
                description=entry.description,
            )
        )
    bars.sort(key=lambda bar: (_kind_rank(bar.kind), bar.start_index))
    return bars


def user_viewing_bars(user: AbstractBaseUser, species: BonsaiSpecies) -> list[ViewingBar]:
    """ユーザーの地域に合わせた、品種 1 つぶんの見ごろの帯（沖縄は空）。"""
    zone = zone_for_region(getattr(user, "region", ""))
    if not is_viewing_supported(zone):
        return []
    return species_viewing_bars(species, zone, int(getattr(user, "climate_adjust", 0) or 0))


def compose_viewing_calendar(
    user: AbstractBaseUser,
    *,
    owned_only: bool = True,
    kind: str | None = None,
    month: int | None = None,
) -> list[ViewingCalendarRow]:
    """年間の見ごろカレンダーの行を返す。

    保有している盆栽は 1 鉢 1 行。``owned_only=False`` なら未保有の品種も
    品種単位の行として後ろに足す。横に読めば「その盆栽の花・実はいつか」、
    縦に読めば「その月に見ごろなのはどれか」が分かる。

    :param kind: ``flower`` / ``fruit`` / ``foliage`` に絞る（帯も絞る）
    :param month: その月に見ごろがかかる行だけに絞る（帯は 1 年ぶん残す）
    :return: 保有 → 未保有、1 月から数えて早く見ごろを迎える順。
        見ごろの情報が無い（または条件に合わない）行は含めない。
    """
    zone = zone_for_region(getattr(user, "region", ""))
    if not is_viewing_supported(zone):
        return []
    adjust = int(getattr(user, "climate_adjust", 0) or 0)

    def bars_for(species: BonsaiSpecies) -> list[ViewingBar]:
        bars = species_viewing_bars(species, zone, adjust)
        if kind:
            bars = [bar for bar in bars if bar.kind == kind]
        if month and not any(month in bar.months for bar in bars):
            return []
        return bars

    rows: list[ViewingCalendarRow] = []
    owned_species_ids: set[str] = set()
    plants = BonsaiPlant.objects.filter(user=user, species__isnull=False)
    plants = plants.select_related("species").prefetch_related("species__viewings")
    bars_by_species: dict[str, list[ViewingBar]] = {}
    for plant in plants:
        species = plant.species
        if species is None:
            continue
        owned_species_ids.add(species.id)
        if species.id not in bars_by_species:
            bars_by_species[species.id] = bars_for(species)
        bars = bars_by_species[species.id]
        if bars:
            rows.append(
                ViewingCalendarRow(
                    label=plant.name,
                    species_name=species.name,
                    species_slug=species.slug,
                    bonsai_id=plant.id,
                    bars=bars,
                )
            )

    if not owned_only:
        for species in BonsaiSpecies.objects.exclude(id__in=owned_species_ids).prefetch_related(
            "viewings"
        ):
            bars = bars_for(species)
            if bars:
                rows.append(
                    ViewingCalendarRow(
                        label=species.name,
                        species_name="",
                        species_slug=species.slug,
                        bonsai_id=None,
                        bars=bars,
                    )
                )

    def first_start(row: ViewingCalendarRow) -> int:
        # 月で絞っているときは、その月にかかる見ごろの始まりで並べる
        candidates = [bar for bar in row.bars if month in bar.months] if month else row.bars
        return min(bar.start_index for bar in candidates)

    rows.sort(key=lambda row: (not row.is_owned, first_start(row), row.label))
    return rows
