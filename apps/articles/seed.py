"""お役立ち記事の初期データ（``seed_articles/``）の投入。

本文は Markdown のまま編集・差分確認できるよう、fixture ではなくファイルで持つ。
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.bonsai.models import BonsaiSpecies

from .models import ArticleSpeciesRelation, ArticleStatus, HelpArticle

SEED_DIR = Path(__file__).resolve().parent / "seed_articles"


@transaction.atomic
def load_seed_articles(author: Any) -> int:
    """同じスラッグの記事が無いものだけを公開状態で登録し、登録した件数を返す。"""
    entries = json.loads((SEED_DIR / "index.json").read_text(encoding="utf-8"))
    species = {s.slug: s for s in BonsaiSpecies.objects.only("pk", "slug")}
    existing = set(HelpArticle.objects.values_list("slug", flat=True))
    now = timezone.now()
    created = 0
    for order, entry in enumerate(entries):
        if entry["slug"] in existing:
            continue
        article = HelpArticle.objects.create(
            slug=entry["slug"],
            title=entry["title"],
            summary=entry["summary"],
            body=(SEED_DIR / f"{entry['slug']}.md").read_text(encoding="utf-8"),
            category=entry["category"],
            is_featured=entry["featured"],
            status=ArticleStatus.PUBLISHED,
            author=author,
            # 一覧は新しい順なので、index.json の並びがそのまま表示順になるようにずらす
            published_at=now - timedelta(minutes=order),
        )
        # 管理画面で削除された品種には関連付けない
        related = [species[slug] for slug in entry["species"] if slug in species]
        ArticleSpeciesRelation.objects.bulk_create(
            ArticleSpeciesRelation(article=article, species=item, relevance=10) for item in related
        )
        created += 1
    return created
