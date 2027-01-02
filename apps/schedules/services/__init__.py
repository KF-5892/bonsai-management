"""schedules ドメインのサービス層。

ToDo 合成（オンデマンド計算 + 完了状態 LEFT JOIN）はここに集約する。
ビュー層は本パッケージの公開関数のみを呼び出すこと。
"""

from __future__ import annotations

from .todos import (
    MonthlySummary,
    Todo,
    TodoGroup,
    TodoGroupMode,
    ViewingBar,
    ViewingCalendarRow,
    ViewingSeason,
    compose_monthly_todos,
    compose_todos_for_range,
    compose_viewing_calendar,
    compose_viewing_seasons,
    compose_yearly_summaries,
    current_week_range,
    format_jun_range,
    get_todo_completion_status,
    group_todos,
    mark_todo_done,
    move_schedule_origin,
    nearest_occurrences,
    next_schedule_date,
    set_todo_status,
    shifted_viewing_range,
    species_viewing_bars,
    summarize_monthly_todos,
    user_viewing_bars,
)

__all__ = [
    "MonthlySummary",
    "Todo",
    "TodoGroup",
    "TodoGroupMode",
    "ViewingBar",
    "ViewingCalendarRow",
    "ViewingSeason",
    "compose_monthly_todos",
    "compose_todos_for_range",
    "compose_viewing_calendar",
    "compose_viewing_seasons",
    "compose_yearly_summaries",
    "current_week_range",
    "format_jun_range",
    "get_todo_completion_status",
    "group_todos",
    "mark_todo_done",
    "move_schedule_origin",
    "nearest_occurrences",
    "next_schedule_date",
    "set_todo_status",
    "shifted_viewing_range",
    "species_viewing_bars",
    "summarize_monthly_todos",
    "user_viewing_bars",
]
