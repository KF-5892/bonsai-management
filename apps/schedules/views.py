"""schedules アプリのビュー定義。

- 月別スケジュール一覧（year, month クエリで切替、デフォルト: 当月）
  作業種別 / 盆栽 / 品種 / タグでの絞り込みと、盆栽ごと / 作業ごとの表示切替に対応
- 年間スケジュール（12 か月の俯瞰）
- 見ごろカレンダー（花・実・紅葉の時期を盆栽 × 月の帯グラフで俯瞰）
- 月末レビュー（対象月の完了率と振り返り）
- 個別スケジュール CRUD
- ToDo 完了アクション（``mark_todo_done`` 経由）
- ToDo のステータス変更（1 件ずつ / まとめて変更の専用画面）
"""

from __future__ import annotations

import csv
from datetime import date, datetime, time
from typing import Any
from urllib.parse import quote, urlencode

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, QueryDict
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import CreateView, DeleteView, UpdateView

from apps.bonsai.models import BonsaiPlant, BonsaiSpecies, Tag, TaskType
from apps.common.mixins import PostLoginRequiredMixin
from apps.common.regions import is_viewing_supported, zone_for_region
from apps.logs.models import CareLog

from .forms import CareScheduleForm
from .models import CareSchedule, CompletionStatus
from .services.todos import (
    VIEWING_KIND_LABELS,
    VIEWING_KIND_ORDER,
    Todo,
    TodoGroupMode,
    compose_monthly_todos,
    compose_todos_for_range,
    compose_viewing_calendar,
    compose_yearly_summaries,
    group_todos,
    move_schedule_origin,
    set_todo_status,
    summarize_monthly_todos,
    task_type_label,
)


def _resolve_year_month(request: HttpRequest) -> date:
    """``?year=YYYY&month=MM`` を読んで対象月の 1 日を返す。

    パース失敗時は当月の 1 日を返す。
    """
    today = timezone.localdate()
    try:
        year = int(request.GET.get("year", today.year))
        month = int(request.GET.get("month", today.month))
        return date(year, month, 1)
    except (TypeError, ValueError):
        return date(today.year, today.month, 1)


def _prev_month(year_month: date) -> date:
    """前月の 1 日を返す。"""
    if year_month.month == 1:
        return date(year_month.year - 1, 12, 1)
    return date(year_month.year, year_month.month - 1, 1)


def _next_month(year_month: date) -> date:
    """翌月の 1 日を返す。"""
    if year_month.month == 12:
        return date(year_month.year + 1, 1, 1)
    return date(year_month.year, year_month.month + 1, 1)


def _start_of_day(value: date) -> datetime:
    """その日の 0 時をカレントタイムゾーンの aware な日時にして返す。"""
    return timezone.make_aware(datetime.combine(value, time.min))


def _resolve_review_month(request: HttpRequest) -> date:
    """月末レビューの対象月を返す（既定は先月）。"""
    raw_year = request.GET.get("year")
    raw_month = request.GET.get("month")
    if raw_year and raw_month and raw_year.isdigit() and raw_month.isdigit():
        month = min(max(int(raw_month), 1), 12)
        return date(int(raw_year), month, 1)
    today = timezone.localdate()
    return _prev_month(date(today.year, today.month, 1))


TODO_FILTER_KEYS = ("bonsai", "species", "tag")

# ステータスの絞り込み。指定が無ければ、これから手を付けるもの（未対応・処理中）だけを出す
DEFAULT_TODO_STATUSES = (CompletionStatus.PENDING.value, CompletionStatus.IN_PROGRESS.value)


def read_todo_filters(request: HttpRequest, prefix: str = "") -> dict[str, str]:
    """やることの絞り込み条件（盆栽 / 品種 / タグ）をクエリから読む。

    ホームはほかの絞り込みと名前がぶつかるため、``prefix="todo_"`` を付けて
    ``?todo_bonsai=`` のように受け取る。複数選択できる作業種別とステータスは
    ``read_todo_task_types`` / ``read_todo_statuses`` で読む。
    """
    return {key: request.GET.get(f"{prefix}{key}", "") for key in TODO_FILTER_KEYS}


def read_todo_task_types(request: HttpRequest, param: str = "task_type") -> list[str]:
    """絞り込む作業種別（複数選択）をクエリから読む。空なら絞り込まない。

    ``?task_type=pruning&task_type=fertilizing`` のように繰り返して指定する。
    """
    return list(dict.fromkeys(value for value in request.GET.getlist(param) if value))


def todo_task_type_options(todos: list[Todo], selected: list[str]) -> list[dict[str, Any]]:
    """作業種別の選択肢（複数選択のチェック）を組み立てる。

    15 種類すべてを並べると選びにくいので、その期間のやることに実際にある種別
    （と、選択中の種別）だけを ``TaskType`` の定義順で出す。同じ表示名になる
    種別は 1 つにまとめる。

    :param todos: 絞り込む前の ToDo
    """
    selected_labels = {task_type_label(value) for value in selected}
    by_label: dict[str, str] = {}
    for value in [*(todo.task_type for todo in todos), *selected]:
        by_label.setdefault(task_type_label(value), value)
    order = {str(label): index for index, (_value, label) in enumerate(TaskType.choices)}
    return [
        {"value": value, "label": label, "checked": label in selected_labels}
        for label, value in sorted(
            by_label.items(), key=lambda item: (order.get(item[0], len(order)), item[0])
        )
    ]


def filter_by_task_types(todos: list[Todo], task_types: list[str]) -> list[Todo]:
    """選ばれた作業種別（いずれか）の ToDo だけを残す。空ならそのまま返す。"""
    if not task_types:
        return todos
    labels = {task_type_label(value) for value in task_types}
    return [t for t in todos if t.task_type_label in labels]


def read_todo_statuses(request: HttpRequest, param: str = "status") -> list[str]:
    """表示するステータス（複数選択）をクエリから読む。

    ``?status=pending&status=done`` のように繰り返して指定する。有効な指定が
    1 つも無ければ既定（未対応・処理中。完了は非表示）にする。
    """
    requested = set(request.GET.getlist(param))
    selected = [value for value in CompletionStatus.values if value in requested]
    return selected or list(DEFAULT_TODO_STATUSES)


def todo_status_chips(
    request: HttpRequest,
    todos: list[Todo],
    selected: list[str],
    param: str = "status",
    anchor: str = "",
) -> list[dict[str, Any]]:
    """ステータスの絞り込みチップ（複数選択のトグル）を組み立てる。

    :param todos: ステータスで絞り込む前の ToDo（チップに件数を出すため）
    :return: ``value`` / ``label`` / ``count`` / ``active`` / ``url`` のリスト。
        ``url`` はそのステータスの選択を反転したときの URL。最後の 1 つは外せない。
    """
    counts = dict.fromkeys(CompletionStatus.values, 0)
    for todo in todos:
        counts[todo.status] += 1

    chips = []
    for value, label in CompletionStatus.choices:
        active = value in selected
        toggled = [
            v for v in CompletionStatus.values if (v in selected) != (v == value)
        ] or selected
        params = request.GET.copy()
        params.pop(param, None)
        if toggled != list(DEFAULT_TODO_STATUSES):
            params.setlist(param, toggled)
        query = params.urlencode()
        chips.append(
            {
                "value": value,
                "label": label,
                "count": counts[value],
                "active": active,
                "url": (f"?{query}" if query else request.path) + anchor,
            }
        )
    return chips


def _filter_query(filters: dict[str, str]) -> str:
    """現在の絞り込みを URL クエリ文字列（先頭の & 付き）に変換する。"""
    parts = [f"{key}={quote(value)}" for key, value in filters.items() if value]
    return ("&" + "&".join(parts)) if parts else ""


def todo_filter_options(user: Any) -> dict[str, Any]:
    """絞り込みフォームの選択肢（盆栽 / 品種 / タグ）と、ステータスの選択肢。"""
    return {
        "filter_plants": BonsaiPlant.objects.filter(user=user),
        "filter_species": BonsaiSpecies.objects.filter(plants__user=user).distinct(),
        "filter_tags": Tag.objects.filter(user=user),
        "todo_statuses": CompletionStatus.choices,
    }


def filter_by_status(todos: list[Todo], statuses: list[str]) -> list[Todo]:
    """選ばれたステータスの ToDo だけを残す。"""
    allowed = set(statuses)
    return [t for t in todos if t.status in allowed]


def filter_todos(user: Any, todos: list[Todo], filters: dict[str, str]) -> list[Todo]:
    """ToDo リストを盆栽 / 品種 / タグで絞り込む（作業種別は ``filter_by_task_types``、
    ステータスは ``filter_by_status``）。

    品種・タグは盆栽 ID の集合に展開してから ``bonsai_id`` で突き合わせる
    （ToDo は品種マスタ由来の仮想タスクを含み、DB クエリで絞れないため）。
    """
    bonsai_id = filters.get("bonsai")
    if bonsai_id:
        todos = [t for t in todos if t.bonsai_id == bonsai_id]

    allowed_ids: set[str] | None = None
    species_id = filters.get("species")
    if species_id:
        allowed_ids = set(
            BonsaiPlant.objects.filter(user=user, species_id=species_id).values_list(
                "id", flat=True
            )
        )
    tag_id = filters.get("tag")
    if tag_id:
        tag_plant_ids = set(
            BonsaiPlant.objects.filter(user=user, tags__id=tag_id).values_list("id", flat=True)
        )
        allowed_ids = tag_plant_ids if allowed_ids is None else allowed_ids & tag_plant_ids

    if allowed_ids is not None:
        todos = [t for t in todos if t.bonsai_id in allowed_ids]
    return todos


# やること一覧の表示方法（盆栽ごと / 作業ごと）を覚えておくセッションキー
GROUP_MODE_SESSION_KEY = "schedules.group_mode"


def resolve_group_mode(request: HttpRequest, param: str = "view") -> str:
    """やることの表示方法（盆栽ごと / 作業ごと）を決める。

    クエリ（既定は ``?view=``）があればそれを採用してセッションに覚え、無ければ
    前回の選択（初回は盆栽ごと）を使う。やること一覧とホームで選択を共有する。
    """
    requested = TodoGroupMode.normalize(request.GET.get(param))
    if requested is not None:
        request.session[GROUP_MODE_SESSION_KEY] = requested
        return requested
    remembered = TodoGroupMode.normalize(request.session.get(GROUP_MODE_SESSION_KEY))
    return remembered or TodoGroupMode.DEFAULT


class ScheduleListView(LoginRequiredMixin, View):
    """当月の ToDo 一覧。

    作業種別 / 盆栽 / 品種 / タグで絞り込め、盆栽ごと / 作業ごとに表示を切り替えられる。
    """

    template_name = "schedules/list.html"

    def get(self, request: HttpRequest) -> HttpResponse:
        from django.shortcuts import render

        year_month = _resolve_year_month(request)
        todos = compose_monthly_todos(request.user, year_month)
        filters = read_todo_filters(request)
        task_types = read_todo_task_types(request)
        task_type_options = todo_task_type_options(todos, task_types)
        todos = filter_todos(request.user, todos, filters)
        todos = filter_by_task_types(todos, task_types)
        # 件数とチップの件数は、ステータスで絞り込む前のものを使う
        total_count = len(todos)
        pending_count = sum(1 for todo in todos if not todo.is_done)
        statuses = read_todo_statuses(request)
        status_chips = todo_status_chips(request, todos, statuses)
        todos = filter_by_status(todos, statuses)
        status_is_default = statuses == list(DEFAULT_TODO_STATUSES)
        status_query = "" if status_is_default else "".join(f"&status={v}" for v in statuses)
        group_mode = resolve_group_mode(request)

        # 前月・次月のリンク
        if year_month.month == 1:
            prev_ym = date(year_month.year - 1, 12, 1)
        else:
            prev_ym = date(year_month.year, year_month.month - 1, 1)
        if year_month.month == 12:
            next_ym = date(year_month.year + 1, 1, 1)
        else:
            next_ym = date(year_month.year, year_month.month + 1, 1)
        return render(
            request,
            self.template_name,
            {
                "todos": todos,
                "groups": group_todos(todos, group_mode),
                "group_mode": group_mode,
                "group_modes": TodoGroupMode.CHOICES,
                "pending_count": pending_count,
                "total_count": total_count,
                "status_chips": status_chips,
                # フォーム送信時にステータスの選択を引き継ぐ（既定のときは付けない）
                "status_params": [] if status_is_default else statuses,
                "bulk_status_url": todo_bulk_status_url(
                    next_url=request.get_full_path(),
                    year_month=year_month,
                    filters=filters,
                    task_types=task_types,
                    statuses=statuses,
                ),
                "year_month": year_month,
                "prev_ym": prev_ym,
                "next_ym": next_ym,
                "filters": filters,
                "task_type_options": task_type_options,
                "filter_query": _filter_query(filters)
                + "".join(f"&task_type={quote(value)}" for value in task_types)
                + status_query,
                "filter_active": any(filters.values()) or bool(task_types),
                **todo_filter_options(request.user),
            },
        )


class TodoExportView(LoginRequiredMixin, View):
    """ToDo を CSV でエクスポートする（家族・代理人への共有用）。

    ``?from=YYYY-MM-DD&to=YYYY-MM-DD`` があればその期間、無ければ
    ``?year=&month=``（既定は当月）の 1 か月分を出力する。
    Excel で開けるよう UTF-8 BOM 付きで返す（docs/サイトマップ.md §11-2）。
    """

    def get(self, request: HttpRequest) -> HttpResponse:
        start = parse_date(request.GET.get("from", "") or "")
        end = parse_date(request.GET.get("to", "") or "")
        if start and end:
            todos = compose_todos_for_range(request.user, start, end)
            label = f"{start:%Y%m%d}-{end:%Y%m%d}"
        else:
            year_month = _resolve_year_month(request)
            todos = compose_monthly_todos(request.user, year_month)
            label = f"{year_month:%Y%m}"

        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="todos_{label}.csv"'
        response.write("\ufeff")  # Excel 用 BOM

        writer = csv.writer(response)
        writer.writerow(["対象の盆栽", "品種", "時期", "やること", "説明", "状態"])
        for todo in todos:
            writer.writerow(
                [
                    todo.bonsai_name or "全体",
                    todo.species_name or "",
                    todo.period or "",
                    todo.title,
                    todo.description,
                    todo.status_label,
                ]
            )
        return response


class YearlyScheduleView(LoginRequiredMixin, View):
    """年間スケジュール（12 か月の月カード縦リスト）。

    docs/サイトマップ.md §9-4 の選択肢 A（月カード縦リスト）を採用する。
    """

    template_name = "schedules/year.html"

    def get(self, request: HttpRequest) -> HttpResponse:
        from django.shortcuts import render

        raw_year = request.GET.get("year")
        year = int(raw_year) if raw_year and raw_year.isdigit() else timezone.localdate().year
        summaries = compose_yearly_summaries(request.user, year)
        today = timezone.localdate()
        return render(
            request,
            self.template_name,
            {
                "year": year,
                "prev_year": year - 1,
                "next_year": year + 1,
                "summaries": summaries,
                "current_month": today.month if today.year == year else None,
                "task_type_labels": dict(TaskType.choices),
            },
        )


class ViewingCalendarView(LoginRequiredMixin, View):
    """見ごろカレンダー（盆栽 × 月の帯グラフ）。

    横に読めば「その盆栽の花・実はいつか」、縦に読めば「その月に見ごろなのは
    どれか」が分かる。``?kind=flower|fruit|foliage`` で種類、``?month=1..12`` で
    その月に見ごろがかかる盆栽、``?scope=all`` で未保有の品種も含める。
    """

    template_name = "schedules/viewing.html"

    def get(self, request: HttpRequest) -> HttpResponse:
        from django.shortcuts import render

        kind = request.GET.get("kind", "")
        if kind not in VIEWING_KIND_ORDER:
            kind = ""
        raw_month = request.GET.get("month", "")
        month = int(raw_month) if raw_month.isdigit() and 1 <= int(raw_month) <= 12 else 0
        scope = "all" if request.GET.get("scope") == "all" else "owned"

        def url_with(**changes: str | int) -> str:
            # ほかの条件は保ったまま 1 項目だけ差し替える（空なら条件を外す）
            params = {"kind": kind, "month": month, "scope": "all" if scope == "all" else ""}
            params.update(changes)
            query = "&".join(f"{key}={value}" for key, value in params.items() if value)
            return f"?{query}" if query else request.path

        user = request.user
        region = getattr(user, "region", "")
        zone = zone_for_region(region)
        rows = compose_viewing_calendar(
            user, owned_only=scope == "owned", kind=kind or None, month=month or None
        )

        # 絞り込んでいないときだけ、帯を出せない盆栽（品種未設定・見ごろ情報なし）を案内する
        plants_without_viewing: list[BonsaiPlant] = []
        if not kind and not month and is_viewing_supported(zone):
            shown_ids = {row.bonsai_id for row in rows}
            plants_without_viewing = [
                plant
                for plant in BonsaiPlant.objects.filter(user=user).order_by("name")
                if plant.id not in shown_ids
            ]

        kind_chips = [
            {"value": "", "label": "すべて", "url": url_with(kind=""), "active": not kind}
        ]
        kind_chips += [
            {
                "value": value,
                "label": VIEWING_KIND_LABELS[value],
                "url": url_with(kind=value),
                "active": kind == value,
            }
            for value in VIEWING_KIND_ORDER
        ]
        month_chips = [{"label": "年間", "url": url_with(month=0), "active": not month}]
        month_chips += [
            {"label": f"{value}月", "url": url_with(month=value), "active": month == value}
            for value in range(1, 13)
        ]

        return render(
            request,
            self.template_name,
            {
                "rows": rows,
                "kind": kind,
                "month": month,
                "scope": scope,
                "kind_chips": kind_chips,
                "month_chips": month_chips,
                "scope_url": url_with(scope="" if scope == "all" else "all"),
                "months": range(1, 13),
                # 月を選んでいればその月、そうでなければ今月の列を強調する
                "highlight_month": month or timezone.localdate().month,
                "plants_without_viewing": plants_without_viewing,
                "viewing_region_set": bool(region),
                "viewing_zone_label": zone.label,
                "viewing_supported": is_viewing_supported(zone),
            },
        )


class MonthlyReviewView(LoginRequiredMixin, View):
    """月末レビュー（既定は先月）。完了率と作業実績の振り返りを表示する。"""

    template_name = "schedules/review.html"

    def get(self, request: HttpRequest) -> HttpResponse:
        from django.shortcuts import render

        year_month = _resolve_review_month(request)
        summary = summarize_monthly_todos(request.user, year_month)

        month_end = _next_month(year_month)
        # performed_at は DateTimeField のため、当月の範囲を aware な日時に変換する
        start_dt = _start_of_day(year_month)
        end_dt = _start_of_day(month_end)
        logs = (
            CareLog.objects.filter(
                user=request.user,
                performed_at__gte=start_dt,
                performed_at__lt=end_dt,
            )
            .select_related("bonsai")
            .prefetch_related("extra_tasks")
            .order_by("-performed_at")
        )

        # 未完了 ToDo（次月へ持ち越す候補）
        pending_todos = [todo for todo in summary.todos if not todo.is_done]

        return render(
            request,
            self.template_name,
            {
                "summary": summary,
                "year_month": year_month,
                "prev_ym": _prev_month(year_month),
                "next_ym": month_end,
                "pending_todos": pending_todos,
                "log_count": logs.count(),
                "logs": logs[:20],
                "task_type_labels": dict(TaskType.choices),
            },
        )


class CareScheduleCreateView(LoginRequiredMixin, CreateView):
    model = CareSchedule
    form_class = CareScheduleForm
    template_name = "schedules/form.html"
    success_url = reverse_lazy("schedules:list")

    def get_form_kwargs(self) -> dict[str, Any]:
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_initial(self) -> dict[str, Any]:
        """盆栽詳細から ``?bonsai=`` 付きで来た場合に対象を初期選択する。"""
        initial = super().get_initial()
        bonsai_id = self.request.GET.get("bonsai")
        if bonsai_id:
            initial["bonsai"] = bonsai_id
        return initial

    def form_valid(self, form: CareScheduleForm) -> HttpResponse:
        form.instance.user = self.request.user
        response = super().form_valid(form)
        messages.success(self.request, "スケジュールを作成しました。")
        return response


class CareScheduleUpdateView(LoginRequiredMixin, UpdateView):
    model = CareSchedule
    form_class = CareScheduleForm
    template_name = "schedules/form.html"
    success_url = reverse_lazy("schedules:list")

    def get_queryset(self) -> QuerySet[CareSchedule]:
        return CareSchedule.objects.filter(user=self.request.user)

    def get_form_kwargs(self) -> dict[str, Any]:
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form: CareScheduleForm) -> HttpResponse:
        old = CareSchedule.objects.get(pk=self.object.pk)
        with transaction.atomic():
            response = super().form_valid(form)
            move_schedule_origin(self.object, old.next_run_at or old.start_date)
        messages.success(self.request, "スケジュールを更新しました。")
        return response


class CareScheduleDeleteView(LoginRequiredMixin, DeleteView):
    model = CareSchedule
    template_name = "schedules/confirm_delete.html"
    success_url = reverse_lazy("schedules:list")

    def get_queryset(self) -> QuerySet[CareSchedule]:
        return CareSchedule.objects.filter(user=self.request.user)

    def form_valid(self, form: Any) -> HttpResponse:
        response = super().form_valid(form)
        messages.success(self.request, "スケジュールを削除しました。")
        return response


class TodoCompleteRedirectView(PostLoginRequiredMixin, View):
    """ToDo の「完了として記録」アクション。

    POST されるとログ作成画面へ source_type / source_ref / year_month /
    bonsai / task_type をクエリパラメータでプリフィルしてリダイレクトする。
    保存後に元の画面へ戻れるよう ``next``（同一サイト内のみ）も渡す。
    実際の ``mark_todo_done`` 呼び出しはログ保存時に行う（重複防止）。
    """

    def post(
        self,
        request: HttpRequest,
        source_type: str,
        source_ref: str,
    ) -> HttpResponseRedirect:
        # year_month
        try:
            year = int(request.POST.get("year", timezone.localdate().year))
            month = int(request.POST.get("month", timezone.localdate().month))
        except (TypeError, ValueError):
            today = timezone.localdate()
            year, month = today.year, today.month
        # 助言の分類（防寒など）は作業種別に無いので、記録画面には渡さない
        task_type = request.POST.get("task_type", "")
        if task_type not in TaskType.values:
            task_type = ""
        next_url = request.POST.get("next", "")
        if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
            next_url = ""
        params = {
            "source_type": source_type,
            "source_ref": source_ref,
            "year_month": f"{year:04d}-{month:02d}",
            "bonsai": request.POST.get("bonsai", ""),
            "task_type": task_type,
            "next": next_url,
        }
        query = urlencode({key: value for key, value in params.items() if value})
        return redirect(f"{reverse('logs:create')}?{query}")


class TodoStatusView(PostLoginRequiredMixin, View):
    """ToDo の作業ステータス（未対応 / 処理中 / 完了）を変える。

    POST: ``status``・``year``・``month``（任意で ``bonsai``・``next``）。
    変更後は ``next``（同一サイト内のみ）か、やること一覧へ戻る。
    """

    def post(
        self,
        request: HttpRequest,
        source_type: str,
        source_ref: str,
    ) -> HttpResponseRedirect:
        today = timezone.localdate()
        try:
            year_month = date(
                int(request.POST.get("year", today.year)),
                int(request.POST.get("month", today.month)),
                1,
            )
        except (TypeError, ValueError):
            year_month = date(today.year, today.month, 1)

        next_url = request.POST.get("next", "")
        if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
            next_url = reverse("schedules:list")

        status = request.POST.get("status", "")
        if status not in CompletionStatus.values:
            messages.error(request, "ステータスを変更できませんでした。")
            return redirect(next_url)

        bonsai = BonsaiPlant.objects.filter(
            user=request.user, id=request.POST.get("bonsai") or None
        ).first()
        set_todo_status(request.user, source_type, source_ref, year_month, status, bonsai=bonsai)
        return redirect(next_url)


def todo_bulk_status_url(
    *,
    next_url: str,
    year_month: date | None = None,
    start: date | None = None,
    end: date | None = None,
    filters: dict[str, str] | None = None,
    task_types: list[str] | None = None,
    statuses: list[str] | None = None,
) -> str:
    """「まとめて変更する」画面の URL。いま見ている期間と絞り込みを引き継ぐ。"""
    params = QueryDict(mutable=True)
    if start and end:
        params["from"] = start.isoformat()
        params["to"] = end.isoformat()
    elif year_month:
        params["year"] = str(year_month.year)
        params["month"] = str(year_month.month)
    for key, value in (filters or {}).items():
        if value:
            params[key] = value
    if task_types:
        params.setlist("task_type", task_types)
    if statuses and statuses != list(DEFAULT_TODO_STATUSES):
        params.setlist("status", statuses)
    params["next"] = next_url
    return f"{reverse('schedules:todo_bulk_status')}?{params.urlencode()}"


class TodoBulkStatusView(LoginRequiredMixin, View):
    """ToDo のステータスをまとめて変更する専用画面。

    GET: 期間（``?year=&month=`` または ``?from=&to=``）と絞り込みに合う ToDo を
    チェックボックス付きで並べる。POST: 選んだ ToDo（``todo`` を複数）を
    ``status`` に変更し、``next`` へ戻る。
    """

    template_name = "schedules/bulk_status.html"

    @staticmethod
    def _scope(data: Any) -> tuple[date, date | None, date | None]:
        """期間の指定を読み、``(対象月, 開始日, 終了日)`` を返す（月指定なら日付は None）。"""
        today = timezone.localdate()
        start = parse_date(data.get("from", "") or "")
        end = parse_date(data.get("to", "") or "")
        try:
            year_month = date(
                int(data.get("year") or today.year), int(data.get("month") or today.month), 1
            )
        except (TypeError, ValueError):
            year_month = date(today.year, today.month, 1)
        return year_month, start, end

    def _todos(self, request: HttpRequest, data: Any) -> tuple[list[Todo], date, Any, Any]:
        year_month, start, end = self._scope(data)
        if start and end:
            return compose_todos_for_range(request.user, start, end), year_month, start, end
        return compose_monthly_todos(request.user, year_month), year_month, None, None

    @staticmethod
    def _safe_next(request: HttpRequest, value: str) -> str:
        if value and url_has_allowed_host_and_scheme(value, allowed_hosts={request.get_host()}):
            return value
        return reverse("schedules:list")

    def get(self, request: HttpRequest) -> HttpResponse:
        from django.shortcuts import render

        todos, year_month, start, end = self._todos(request, request.GET)
        filters = read_todo_filters(request)
        task_types = read_todo_task_types(request)
        todos = filter_by_task_types(filter_todos(request.user, todos, filters), task_types)
        statuses = read_todo_statuses(request)
        status_chips = todo_status_chips(request, todos, statuses)
        todos = filter_by_status(todos, statuses)
        group_mode = resolve_group_mode(request)

        return render(
            request,
            self.template_name,
            {
                # 表の並びは、遷移元の表示方法（盆栽ごと / 作業ごと）に合わせる
                "todos": [todo for group in group_todos(todos, group_mode) for todo in group.todos],
                "status_chips": status_chips,
                "todo_statuses": CompletionStatus.choices,
                "year_month": year_month,
                "range_start": start,
                "range_end": end,
                "filter_active": any(filters.values()) or bool(task_types),
                "next_url": self._safe_next(request, request.GET.get("next", "")),
                # 確定後・入力エラー時にこの画面へ戻るための URL
                "self_url": request.get_full_path(),
            },
        )

    def post(self, request: HttpRequest) -> HttpResponseRedirect:
        next_url = self._safe_next(request, request.POST.get("next", ""))
        back_url = self._safe_next(request, request.POST.get("self", ""))

        status = request.POST.get("status", "")
        selected = set(request.POST.getlist("todo"))
        if status not in CompletionStatus.values:
            messages.error(request, "変更後のステータスを選んでください。")
            return redirect(back_url)
        if not selected:
            messages.error(request, "変更するやることを選んでください。")
            return redirect(back_url)

        # 送られてきたキーをそのまま信用せず、その期間に実在する ToDo だけを変更する
        todos, _year_month, _start, _end = self._todos(request, request.POST)
        changed = 0
        for todo in todos:
            month = todo.completion_month
            if todo.key not in selected or month is None:
                continue
            selected.discard(todo.key)
            if todo.status != status:
                set_todo_status(request.user, todo.source_type, todo.source_ref, month, status)
            changed += 1

        label = CompletionStatus(status).label
        if changed:
            messages.success(request, f"{changed}件を「{label}」に変更しました。")
        else:
            messages.error(request, "変更できるやることがありませんでした。")
        return redirect(next_url)
