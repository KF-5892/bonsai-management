"""bonsai アプリのビュー定義。

ホーム + 盆栽 CRUD + 品種詳細を提供する。
ホームは ``compose_monthly_todos`` を呼び、当月の ToDo と
ユーザーが所有する盆栽の一覧を組み合わせて描画する。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, QuerySet
from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views import View
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
)

from apps.common.regions import is_viewing_supported, zone_for_region
from apps.logs.models import with_task_type
from apps.schedules.services.todos import (
    DEFAULT_VIEWING_KIND_LABEL,
    VIEWING_KIND_LABELS,
    TodoGroupMode,
    ViewingCalendarRow,
    compose_monthly_todos,
    compose_todos_for_range,
    compose_viewing_seasons,
    current_week_range,
    format_jun_range,
    group_todos,
    shifted_viewing_range,
    user_viewing_bars,
)
from apps.schedules.views import (
    TODO_FILTER_KEYS,
    filter_by_status,
    filter_by_task_types,
    filter_todos,
    read_todo_filters,
    read_todo_statuses,
    read_todo_task_types,
    resolve_group_mode,
    todo_bulk_status_url,
    todo_filter_options,
    todo_status_chips,
    todo_task_type_options,
)

from .forms import BonsaiMediaForm, BonsaiPlantForm, TagForm
from .models import (
    BonsaiMedia,
    BonsaiPlant,
    BonsaiSpecies,
    HealthStatus,
    SpeciesCategory,
    Tag,
    TaskType,
)

# 盆栽カードの「次の作業」行に出す Material Symbols アイコン（Stitch _2 準拠）
TASK_TYPE_ICONS: dict[str, str] = {
    TaskType.WATERING.value: "water_drop",
    TaskType.LEAF_MISTING.value: "water_drop",
    TaskType.FERTILIZING.value: "compost",
    TaskType.PRUNING.value: "content_cut",
    TaskType.BUD_PINCHING.value: "content_cut",
    TaskType.DEFOLIATION.value: "content_cut",
    TaskType.REPOTTING.value: "potted_plant",
    TaskType.PEST_CONTROL.value: "pest_control",
    TaskType.OBSERVATION.value: "visibility",
    TaskType.WIRING.value: "cable",
    TaskType.UNWIRING.value: "cable",
}
DEFAULT_TASK_ICON = "eco"

# 盆栽詳細のタブ構成（docs/サイトマップ.md §1「盆栽 詳細」）
DETAIL_TABS: list[tuple[str, str]] = [
    ("overview", "概要"),
    ("logs", "作業履歴"),
    ("schedules", "スケジュール"),
    ("media", "メディア"),
    ("repotting", "植え替え履歴"),
    ("compare", "成長比較"),
]
DETAIL_TAB_KEYS = {key for key, _label in DETAIL_TABS}

# 植え替えの目安年数（品種カテゴリ別）。品種未設定は広葉樹相当として扱う。
REPOTTING_INTERVAL_YEARS: dict[str, int] = {
    SpeciesCategory.CONIFER.value: 3,
    SpeciesCategory.BROADLEAF.value: 2,
    SpeciesCategory.FLOWERING.value: 2,
    SpeciesCategory.FRUITING.value: 2,
    SpeciesCategory.OTHER.value: 2,
}
DEFAULT_REPOTTING_INTERVAL_YEARS = 2

# ホームの「やること」に最初から表示する件数（残りは「すべて表示」で展開）
HOME_TODO_LIMIT = 5

# 盆栽詳細のワンタップ記録（付帯情報なしで成立する高頻度作業）
QUICK_TASKS: list[tuple[str, str, str]] = [
    (TaskType.WATERING.value, "潅水", "water_drop"),
    (TaskType.LEAF_MISTING.value, "葉水", "water_drop"),
    (TaskType.OBSERVATION.value, "観察", "visibility"),
]

# マイ盆栽一覧の表示切替（docs/サイトマップ.md §11-4）
VIEW_MODES: list[tuple[str, str]] = [
    ("card", "カード"),
    ("species", "品種別"),
    ("tag", "タグ別"),
]


def estimate_next_repotting(plant: BonsaiPlant, last_repot: Any) -> date | None:
    """次回植え替えの目安日を返す（履歴が無ければ ``None``）。

    品種カテゴリ別の目安年数を最終植え替え日に加算する簡易ルール。
    ``date.replace`` は 2/29 で失敗するため、その場合は 2/28 に丸める。
    """
    if last_repot is None:
        return None
    category = plant.species.category if plant.species else ""
    years = REPOTTING_INTERVAL_YEARS.get(category, DEFAULT_REPOTTING_INTERVAL_YEARS)
    base = timezone.localtime(last_repot.performed_at).date()
    try:
        return base.replace(year=base.year + years)
    except ValueError:  # 2/29
        return base.replace(year=base.year + years, day=28)


def group_plants(plants: list[BonsaiPlant], view_mode: str) -> list[tuple[str, list[BonsaiPlant]]]:
    """マイ盆栽の表示切替（カード / 品種別 / タグ別）に応じてグルーピングする。

    ``card`` は単一グループ、``species`` は品種名、``tag`` はタグ名で束ねる
    （タグ別では複数タグを持つ盆栽は各グループに現れる）。
    """
    if view_mode == "species":
        groups: dict[str, list[BonsaiPlant]] = {}
        for plant in plants:
            key = plant.species.name if plant.species else "品種未設定"
            groups.setdefault(key, []).append(plant)
        return sorted(groups.items())
    if view_mode == "tag":
        groups = {}
        for plant in plants:
            tags = list(plant.tags.all())
            if not tags:
                groups.setdefault("タグなし", []).append(plant)
                continue
            for tag in tags:
                groups.setdefault(tag.name, []).append(plant)
        return sorted(groups.items())
    return [("", plants)]


class HomeView(LoginRequiredMixin, TemplateView):
    """ホーム画面。

    - 「やること」: ``compose_monthly_todos`` / ``compose_todos_for_range``
      の結果（``?range=month|week|custom`` で期間を切替、
      ``?todo_view=bonsai|task`` で盆栽ごと / 作業ごとの表示を切替、
      ``?todo_status=``（複数可。既定は未対応・処理中）と ``?todo_bonsai=`` などで絞り込み）
    - 「見ごろ」: ``compose_viewing_seasons`` の結果（``?viewing=owned|all`` で
      保有品種のみ / すべての品種を切替。既定は保有品種のみ）
    - 「マイ盆栽」: ``BonsaiPlant.objects.filter(user=request.user)``
      に名前検索（``?q=``）と健康状態絞り込み（``?status=``）を適用し、
      ``?view=card|species|tag`` で表示をグルーピングする
    """

    template_name = "home.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        today = timezone.localdate()
        year_month = date(today.year, today.month, 1)
        ctx["year_month"] = year_month

        ctx.update(self._todo_context(today, year_month))
        ctx.update(self._viewing_context(year_month))

        base_qs = (
            BonsaiPlant.objects.filter(user=self.request.user)
            .select_related("species", "cover_media")
            .prefetch_related("tags")
        )
        # 空状態の判定は絞り込み前の所持数で行う（検索 0 件と未登録を区別する）
        ctx["has_plants"] = base_qs.exists()

        q = self.request.GET.get("q", "").strip()
        status = self.request.GET.get("status", "")
        if status not in HealthStatus.values:
            status = ""
        if q:
            base_qs = base_qs.filter(name__icontains=q)
        if status:
            base_qs = base_qs.filter(health_status=status)
        plants = list(base_qs)

        # 各盆栽の「次の作業」= 当月 ToDo のうち未完了で個体に紐付く先頭のもの
        next_tasks: dict[str, dict[str, str]] = {}
        for todo in ctx["monthly_todos"]:
            if not todo.bonsai_id or todo.bonsai_id in next_tasks:
                continue
            if todo.is_done:
                continue
            try:
                label = str(TaskType(todo.task_type).label)
            except ValueError:
                label = todo.title
            if todo.period:
                label = f"{label}（{todo.period}）"
            next_tasks[todo.bonsai_id] = {
                "icon": TASK_TYPE_ICONS.get(todo.task_type, DEFAULT_TASK_ICON),
                "label": label,
            }
        for plant in plants:
            plant.next_task = next_tasks.get(plant.id)

        view_mode = self.request.GET.get("view", "card")
        if view_mode not in {"card", "species", "tag"}:
            view_mode = "card"
        ctx["view_mode"] = view_mode
        ctx["view_modes"] = VIEW_MODES
        ctx["plant_groups"] = group_plants(plants, view_mode)

        ctx["plants"] = plants
        ctx["q"] = q
        ctx["status_filter"] = status
        return ctx

    def _viewing_context(self, year_month: date) -> dict[str, Any]:
        """当月の「見ごろ」と、対象品種の切替リンクを組み立てる。"""
        scope = self.request.GET.get("viewing", "owned")
        if scope not in {"owned", "all"}:
            scope = "owned"

        def scope_url(value: str) -> str:
            # ほかの絞り込み（期間・検索など）は保ったまま viewing だけ差し替える
            params = self.request.GET.copy()
            params.pop("viewing", None)
            if value != "owned":
                params["viewing"] = value
            return f"?{params.urlencode()}"

        user = self.request.user
        region = getattr(user, "region", "")
        zone = zone_for_region(region)
        return {
            "viewing_scope": scope,
            "viewing_seasons": compose_viewing_seasons(
                user, year_month, owned_only=scope == "owned"
            ),
            # 見ごろは地域（気候区分）で補正する。未設定なら基準値のまま
            "viewing_region_set": bool(region),
            "viewing_zone_label": zone.label,
            "viewing_supported": is_viewing_supported(zone),
            "viewing_owned_url": scope_url("owned"),
            "viewing_all_url": scope_url("all"),
        }

    def _todo_context(self, today: date, year_month: date) -> dict[str, Any]:
        """期間切替（今月 / 今週 / カスタム）に応じた ToDo を組み立てる。"""
        range_mode = self.request.GET.get("range", "month")
        if range_mode not in {"month", "week", "custom"}:
            range_mode = "month"

        monthly_todos = compose_monthly_todos(self.request.user, year_month)
        range_start: date | None = None
        range_end: date | None = None

        if range_mode == "week":
            range_start, range_end = current_week_range(today)
        elif range_mode == "custom":
            range_start = parse_date(self.request.GET.get("from", "")) or today
            range_end = parse_date(self.request.GET.get("to", "")) or range_start

        if range_start is not None and range_end is not None:
            todos = compose_todos_for_range(self.request.user, range_start, range_end)
        else:
            todos = monthly_todos

        # 絞り込み（作業種別は複数選択 / 盆栽 / 品種 / タグ）。マイ盆栽の ?status= などと
        # ぶつからないよう、クエリ名には todo_ を付ける
        filters = read_todo_filters(self.request, prefix="todo_")
        task_types = read_todo_task_types(self.request, param="todo_task_type")
        task_type_options = todo_task_type_options(todos, task_types)
        todos = filter_todos(self.request.user, todos, filters)
        todos = filter_by_task_types(todos, task_types)
        filter_names = {f"todo_{key}" for key in TODO_FILTER_KEYS} | {"todo_task_type"}

        def url_with(remove: set[str], **changes: str) -> str:
            # ほかの条件は保ったまま、指定したクエリだけ外す・差し替える
            params = self.request.GET.copy()
            for name in remove:
                params.pop(name, None)
            for name, value in changes.items():
                params[name] = value
            query = params.urlencode()
            return f"?{query}#todos" if query else f"{self.request.path}#todos"

        def range_url(value: str) -> str:
            # 期間だけ差し替える（range を先頭に置き、カスタム期間の from/to は外す）
            params = QueryDict(mutable=True)
            params["range"] = value
            for name, values in self.request.GET.lists():
                if name not in {"range", "from", "to", "todos"}:
                    params.setlist(name, values)
            return f"?{params.urlencode()}"

        def hidden_fields(exclude: set[str]) -> list[tuple[str, str]]:
            # GET フォームで、ほかの条件を引き継ぐための hidden 項目（複数値もそのまま）
            return [
                (name, value)
                for name, values in self.request.GET.lists()
                if name not in exclude
                for value in values
            ]

        # 件数は、ステータスで絞り込む前のもの（完了を隠していても「何件完了」を出す）
        total = len(todos)
        done = sum(1 for todo in todos if todo.is_done)
        # 表示するステータス（複数選択）。既定は未対応・処理中で、完了は隠す
        statuses = read_todo_statuses(self.request, param="todo_status")
        status_chips = todo_status_chips(
            self.request, todos, statuses, param="todo_status", anchor="#todos"
        )
        todos = filter_by_status(todos, statuses)
        # 多鉢だと ToDo が数十件になるため、先頭だけ見せて残りは展開リンクで表示する
        show_all = self.request.GET.get("todos") == "all"
        visible_todos = todos if show_all else todos[:HOME_TODO_LIMIT]
        # 表示方法（盆栽ごと / 作業ごと）。``view`` はマイ盆栽の表示切替で使用済み
        group_mode = resolve_group_mode(self.request, param="todo_view")

        return {
            "todos": visible_todos,
            "todo_groups": group_todos(visible_todos, group_mode),
            "todo_group_mode": group_mode,
            "todo_group_modes": [
                (value, label, url_with(set(), todo_view=value))
                for value, label in TodoGroupMode.CHOICES
            ],
            "hidden_todo_count": len(todos) - len(visible_todos),
            "todos_expanded": show_all,
            "todo_filters": filters,
            "todo_filter_active": any(filters.values()) or bool(task_types),
            "task_type_options": task_type_options,
            "todo_filter_hidden": hidden_fields(filter_names),
            "todo_filter_clear_url": url_with(filter_names | {"todo_status"}),
            "status_chips": status_chips,
            "todo_matched": total,
            "bulk_status_url": todo_bulk_status_url(
                next_url=f"{self.request.get_full_path()}#todos",
                year_month=year_month,
                start=range_start,
                end=range_end,
                filters=filters,
                task_types=task_types,
                statuses=statuses,
            ),
            **todo_filter_options(self.request.user),
            "range_month_url": range_url("month"),
            "range_week_url": range_url("week"),
            "range_form_hidden": hidden_fields({"range", "from", "to", "todos"}),
            "show_all_todos_url": url_with(set(), todos="all"),
            "monthly_todos": monthly_todos,
            "range_mode": range_mode,
            "range_start": range_start,
            "range_end": range_end,
            "todo_total": total,
            "todo_done": done,
        }


# ---------------------------------------------------------------------------
# Bonsai CRUD
# ---------------------------------------------------------------------------
class BonsaiPlantCreateView(LoginRequiredMixin, CreateView):
    model = BonsaiPlant
    form_class = BonsaiPlantForm
    template_name = "bonsai/form.html"

    def get_form_kwargs(self) -> dict[str, Any]:
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form: BonsaiPlantForm) -> HttpResponse:
        form.instance.user = self.request.user
        response = super().form_valid(form)
        messages.success(self.request, f"盆栽「{self.object.name}」を登録しました。")
        return response

    def get_success_url(self) -> str:
        return reverse_lazy("bonsai:detail", kwargs={"pk": self.object.pk})


class BonsaiPlantDetailView(LoginRequiredMixin, DetailView):
    model = BonsaiPlant
    template_name = "bonsai/detail.html"
    context_object_name = "plant"

    def get_queryset(self) -> QuerySet[BonsaiPlant]:
        return BonsaiPlant.objects.filter(user=self.request.user).select_related(
            "species", "cover_media"
        )

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        plant: BonsaiPlant = ctx["plant"]
        tab = self.request.GET.get("tab", "overview")
        if tab not in DETAIL_TAB_KEYS:
            tab = "overview"
        ctx["tab"] = tab
        ctx["tabs"] = DETAIL_TABS

        # 概要タブ: 当月 ToDo のうちこの個体に紐づくもの
        today = timezone.localdate()
        year_month = date(today.year, today.month, 1)
        ctx["year_month"] = year_month
        ctx["plant_todos"] = [
            todo
            for todo in compose_monthly_todos(self.request.user, year_month)
            if todo.bonsai_id == plant.id
        ]

        # 概要タブ: この鉢の見ごろ（花・実・紅葉）。ユーザーの地域に合わせて補正する
        species = plant.species
        bars = user_viewing_bars(self.request.user, species) if species else []
        ctx["viewing_row"] = (
            ViewingCalendarRow(
                label=plant.name,
                species_name=species.name,
                species_slug=species.slug,
                bonsai_id=plant.id,
                bars=bars,
            )
            if species and bars
            else None
        )
        ctx["months"] = range(1, 13)
        ctx["highlight_month"] = today.month

        ctx["recent_logs"] = (
            plant.logs.select_related("fertilizer").prefetch_related("extra_tasks").all()[:10]
        )
        ctx["log_count"] = plant.logs.count()
        ctx["quick_tasks"] = QUICK_TASKS
        ctx["schedules"] = plant.schedules.filter(is_active=True)
        ctx["media"] = plant.media.all()[:12]
        ctx["media_count"] = plant.media.count()

        # 植え替え履歴タブ
        repot_logs = list(with_task_type(plant.logs.all(), TaskType.REPOTTING)[:20])
        ctx["repot_logs"] = repot_logs
        last_repot = repot_logs[0] if repot_logs else None
        ctx["last_repot"] = last_repot
        ctx["next_repot_estimate"] = estimate_next_repotting(plant, last_repot)

        # 成長比較タブ: 既定は「最古 × 最新」、?before=&after= で上書き
        ctx["compare_before"], ctx["compare_after"] = self._resolve_compare_pair(plant)
        ctx["compare_candidates"] = plant.media.all()[:60]
        return ctx

    def _resolve_compare_pair(
        self, plant: BonsaiPlant
    ) -> tuple[BonsaiMedia | None, BonsaiMedia | None]:
        """成長比較タブで並べる Before / After の 2 枚を決める。"""
        media_qs = plant.media.all()
        before_id = self.request.GET.get("before")
        after_id = self.request.GET.get("after")
        before = media_qs.filter(pk=before_id).first() if before_id else None
        after = media_qs.filter(pk=after_id).first() if after_id else None
        if before is None or after is None:
            ordered = list(media_qs.order_by("created_at"))
            if len(ordered) >= 2:
                before = before or ordered[0]
                after = after or ordered[-1]
        return before, after


class BonsaiPlantUpdateView(LoginRequiredMixin, UpdateView):
    model = BonsaiPlant
    form_class = BonsaiPlantForm
    template_name = "bonsai/form.html"

    def get_queryset(self) -> QuerySet[BonsaiPlant]:
        return BonsaiPlant.objects.filter(user=self.request.user)

    def get_form_kwargs(self) -> dict[str, Any]:
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form: BonsaiPlantForm) -> HttpResponse:
        response = super().form_valid(form)
        messages.success(self.request, f"盆栽「{self.object.name}」を更新しました。")
        return response

    def get_success_url(self) -> str:
        return reverse_lazy("bonsai:detail", kwargs={"pk": self.object.pk})


class BonsaiPlantDeleteView(LoginRequiredMixin, DeleteView):
    model = BonsaiPlant
    template_name = "bonsai/confirm_delete.html"
    success_url = reverse_lazy("bonsai:home")

    def get_queryset(self) -> QuerySet[BonsaiPlant]:
        return BonsaiPlant.objects.filter(user=self.request.user)

    def form_valid(self, form: Any) -> HttpResponse:
        response = super().form_valid(form)
        messages.success(self.request, f"盆栽「{self.object.name}」を削除しました。")
        return response


# ---------------------------------------------------------------------------
# Species detail (誰でも閲覧可)
# ---------------------------------------------------------------------------
class BonsaiSpeciesDetailView(DetailView):
    model = BonsaiSpecies
    template_name = "bonsai/species_detail.html"
    context_object_name = "species"
    slug_field = "slug"
    slug_url_kwarg = "slug"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        species: BonsaiSpecies = ctx["species"]
        # 月別タスクを月ごとに整理
        tasks_by_month: dict[int, list[dict[str, Any]]] = {}
        for task in species.monthly_tasks or []:
            if not isinstance(task, dict):
                continue
            try:
                m = int(task.get("month"))
            except (TypeError, ValueError):
                continue
            # 生値（"bud_pinching" 等）ではなく表示ラベルを併せて渡す
            task_type = str(task.get("task_type", "") or "")
            try:
                label = str(TaskType(task_type).label)
            except ValueError:
                label = task_type or "作業"
            tasks_by_month.setdefault(m, []).append({**task, "label": label})
        ctx["tasks_by_month"] = sorted(tasks_by_month.items())
        # 見ごろ（基準値のまま。地域補正はホームの「見ごろ」で行う）
        viewing = []
        for entry in species.viewing_seasons or []:
            base = shifted_viewing_range(entry)
            if base is None:
                continue
            kind = str(entry.get("kind") or "")
            viewing.append(
                {
                    "kind_label": VIEWING_KIND_LABELS.get(kind, DEFAULT_VIEWING_KIND_LABEL),
                    "period_label": format_jun_range(*base),
                    "description": entry.get("description", ""),
                }
            )
        ctx["viewing_seasons"] = viewing
        ctx["current_month"] = timezone.localdate().month
        # 関連記事
        from apps.articles.models import ArticleStatus, HelpArticle

        ctx["related_articles"] = HelpArticle.objects.filter(
            related_species=species,
            status=ArticleStatus.PUBLISHED,
        ).distinct()[:10]
        # ログイン中なら、この品種に該当する自分の盆栽を並べる
        if self.request.user.is_authenticated:
            ctx["my_plants"] = BonsaiPlant.objects.filter(
                user=self.request.user, species=species
            ).select_related("cover_media")
        return ctx


# ---------------------------------------------------------------------------
# メディア（年別ギャラリー / アップロード / カバー設定 / 削除）
# ---------------------------------------------------------------------------
class BonsaiMediaGalleryView(LoginRequiredMixin, DetailView):
    """盆栽 1 個体の写真を年 → 月でグルーピングして表示する（Stitch _12）。"""

    model = BonsaiPlant
    template_name = "bonsai/media_gallery.html"
    context_object_name = "plant"

    def get_queryset(self) -> QuerySet[BonsaiPlant]:
        return BonsaiPlant.objects.filter(user=self.request.user)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        plant: BonsaiPlant = ctx["plant"]
        media = list(plant.media.all())

        # 撮影日（未設定なら登録日）を基準に年・月でまとめる
        def sort_key(item: BonsaiMedia) -> date:
            return item.taken_at or timezone.localtime(item.created_at).date()

        years = sorted({sort_key(m).year for m in media}, reverse=True)
        selected = self.request.GET.get("year")
        selected_year = int(selected) if selected and selected.isdigit() else None
        if selected_year not in years:
            selected_year = years[0] if years else None

        by_month: dict[int, list[BonsaiMedia]] = {}
        for item in media:
            key = sort_key(item)
            if selected_year is not None and key.year != selected_year:
                continue
            by_month.setdefault(key.month, []).append(item)

        ctx["years"] = years
        ctx["selected_year"] = selected_year
        ctx["media_by_month"] = sorted(by_month.items(), reverse=True)
        ctx["total_count"] = len(media)
        return ctx


class BonsaiMediaCreateView(LoginRequiredMixin, CreateView):
    """写真アップロード。最初の 1 枚は自動的にカバー画像にする。"""

    model = BonsaiMedia
    form_class = BonsaiMediaForm
    template_name = "bonsai/media_form.html"

    def get_plant(self) -> BonsaiPlant:
        return get_object_or_404(BonsaiPlant, pk=self.kwargs["pk"], user=self.request.user)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        ctx["plant"] = self.get_plant()
        return ctx

    def form_valid(self, form: BonsaiMediaForm) -> HttpResponse:
        plant = self.get_plant()
        form.instance.bonsai = plant
        response = super().form_valid(form)
        if plant.cover_media_id is None:
            plant.cover_media = self.object
            plant.save(update_fields=["cover_media", "updated_at"])
        messages.success(self.request, "写真をアップロードしました。")
        return response

    def get_success_url(self) -> str:
        return reverse_lazy("bonsai:media_gallery", kwargs={"pk": self.kwargs["pk"]})


class BonsaiMediaSetCoverView(LoginRequiredMixin, View):
    """指定した写真をカバー画像に設定する（POST のみ）。"""

    def post(self, request: HttpRequest, pk: str, media_pk: str) -> HttpResponse:
        plant = get_object_or_404(BonsaiPlant, pk=pk, user=request.user)
        media = get_object_or_404(BonsaiMedia, pk=media_pk, bonsai=plant)
        plant.cover_media = media
        plant.save(update_fields=["cover_media", "updated_at"])
        messages.success(request, "カバー画像を変更しました。")
        return redirect("bonsai:media_gallery", pk=plant.pk)


class BonsaiMediaDeleteView(LoginRequiredMixin, View):
    """写真を削除する（POST のみ）。カバーだった場合は別の写真へ付け替える。"""

    def post(self, request: HttpRequest, pk: str, media_pk: str) -> HttpResponse:
        plant = get_object_or_404(BonsaiPlant, pk=pk, user=request.user)
        media = get_object_or_404(BonsaiMedia, pk=media_pk, bonsai=plant)
        was_cover = plant.cover_media_id == media.pk
        media.delete()
        if was_cover:
            plant.cover_media = plant.media.first()
            plant.save(update_fields=["cover_media", "updated_at"])
        messages.success(request, "写真を削除しました。")
        return redirect("bonsai:media_gallery", pk=plant.pk)


# ---------------------------------------------------------------------------
# Tag CRUD（ライブラリ配下）
# ---------------------------------------------------------------------------
class TagListView(LoginRequiredMixin, ListView):
    """タグ管理一覧。各タグの利用件数も併せて表示する。"""

    model = Tag
    template_name = "bonsai/tag_list.html"
    context_object_name = "tags"

    def get_queryset(self) -> QuerySet[Tag]:
        return (
            Tag.objects.filter(user=self.request.user)
            .annotate(plant_count=Count("bonsai_plants"))
            .order_by("name")
        )


class TagCreateView(LoginRequiredMixin, CreateView):
    model = Tag
    form_class = TagForm
    template_name = "bonsai/tag_form.html"
    success_url = reverse_lazy("bonsai:tag_list")

    def get_form_kwargs(self) -> dict[str, Any]:
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form: TagForm) -> HttpResponse:
        form.instance.user = self.request.user
        response = super().form_valid(form)
        messages.success(self.request, f"タグ「{self.object.name}」を作成しました。")
        return response


class TagUpdateView(LoginRequiredMixin, UpdateView):
    model = Tag
    form_class = TagForm
    template_name = "bonsai/tag_form.html"
    success_url = reverse_lazy("bonsai:tag_list")

    def get_queryset(self) -> QuerySet[Tag]:
        return Tag.objects.filter(user=self.request.user)

    def get_form_kwargs(self) -> dict[str, Any]:
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form: TagForm) -> HttpResponse:
        response = super().form_valid(form)
        messages.success(self.request, f"タグ「{self.object.name}」を更新しました。")
        return response


class TagDeleteView(LoginRequiredMixin, DeleteView):
    model = Tag
    template_name = "bonsai/tag_confirm_delete.html"
    success_url = reverse_lazy("bonsai:tag_list")
    context_object_name = "tag"

    def get_queryset(self) -> QuerySet[Tag]:
        return Tag.objects.filter(user=self.request.user)

    def form_valid(self, form: Any) -> HttpResponse:
        name = self.object.name if self.object else ""
        response = super().form_valid(form)
        messages.success(self.request, f"タグ「{name}」を削除しました。")
        return response


def healthcheck(request: HttpRequest) -> HttpResponse:
    """簡易ヘルスチェック（テスト・LB 等用、ログイン不要）。"""
    del request
    return HttpResponse("ok", content_type="text/plain")
