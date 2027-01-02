"""アプリ横断の共通ビュー。

グローバル検索（盆栽 / 作業ログ / お役立ち記事の横断検索）を提供する
（docs/サイトマップ.md §11-9）。
"""

from __future__ import annotations

from typing import Any

from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import DatabaseError, connection
from django.db.models import Case, Q, When
from django.http import HttpRequest, HttpResponse
from django.views.decorators.http import require_GET
from django.views.generic import TemplateView

from apps.articles.models import ArticleStatus, HelpArticle
from apps.bonsai.models import BonsaiPlant, BonsaiSpecies, SpeciesTask, TaskType
from apps.bonsai.readings import contains, species_q
from apps.logs.models import CareLog, CareLogExtraTask

RESULT_LIMIT = 20


@require_GET
def healthz(request: HttpRequest) -> HttpResponse:
    """PaaS の死活監視用エンドポイント（ログイン不要）。

    アプリが起動しているだけでなく DB へ到達できるかまで確認し、
    到達できなければ 503 を返してダッシュボード側で異常に気づけるようにする。
    """
    del request
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        return HttpResponse("db unavailable", status=503, content_type="text/plain")
    return HttpResponse("ok", content_type="text/plain")


class GlobalSearchView(LoginRequiredMixin, TemplateView):
    """盆栽・作業ログ・記事・品種を横断して検索する。"""

    template_name = "search.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        query = self.request.GET.get("q", "").strip()
        ctx["q"] = query
        if not query:
            ctx["has_query"] = False
            return ctx

        user = self.request.user
        plants = list(
            BonsaiPlant.objects.filter(user=user)
            .filter(
                Q(name__icontains=query) | Q(notes__icontains=query) | species_q(query, "species__")
            )
            .select_related("species")[:RESULT_LIMIT]
        )
        log_match = (
            Q(notes__icontains=query)
            | Q(bonsai__name__icontains=query)
            | species_q(query, "bonsai__species__")
        )
        # 作業の表示名（潅水など）でも探す。追加の作業は、結合で行が重ならないよう副問い合わせにする
        if task_types := [
            value for value, label in TaskType.choices if contains(str(label), query)
        ]:
            log_match |= Q(task_type__in=task_types) | Q(
                pk__in=CareLogExtraTask.objects.filter(task_type__in=task_types).values("log")
            )
        logs = list(
            CareLog.objects.filter(user=user)
            .filter(log_match)
            .select_related("bonsai")
            .prefetch_related("extra_tasks")
            .order_by("-performed_at")[:RESULT_LIMIT]
        )
        articles = list(
            HelpArticle.objects.filter(status=ArticleStatus.PUBLISHED).filter(
                Q(title__icontains=query) | Q(summary__icontains=query) | Q(body__icontains=query)
            )[:RESULT_LIMIT]
        )
        name_match = species_q(query)
        species = list(
            BonsaiSpecies.objects.filter(
                name_match
                | Q(scientific_name__icontains=query)
                | Q(
                    pk__in=SpeciesTask.objects.filter(description__icontains=query).values(
                        "species"
                    )
                )
            )
            # 作業の説明だけに出てくる品種は後ろに回す
            .order_by(Case(When(name_match, then=0), default=1), "name")[:RESULT_LIMIT]
        )

        ctx.update(
            {
                "has_query": True,
                "plants": plants,
                "logs": logs,
                "articles": articles,
                "species_list": species,
                "total_count": len(plants) + len(logs) + len(articles) + len(species),
            }
        )
        return ctx
