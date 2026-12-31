"""初期データの記事のテスト。"""

from __future__ import annotations

import json
import re

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse

from apps.articles.models import ArticleCategory, ArticleSpeciesRelation, HelpArticle
from apps.articles.seed import SEED_DIR, load_seed_articles
from apps.bonsai.models import BonsaiSpecies

ENTRIES = json.loads((SEED_DIR / "index.json").read_text(encoding="utf-8"))


@pytest.fixture
def author(db):
    call_command("loaddata", "bonsai_species_seed", verbosity=0)
    return get_user_model().objects.create_user("writer@example.com", "pw12345!")


def test_index_matches_files():
    assert {f"{e['slug']}.md" for e in ENTRIES} == {p.name for p in SEED_DIR.glob("*.md")}
    assert {e["category"] for e in ENTRIES} <= set(ArticleCategory.values)


def test_every_article_renders_and_links_to_species(client, author):
    assert load_seed_articles(author) == len(ENTRIES)
    assert load_seed_articles(author) == 0  # 再実行しても重複しない
    assert ArticleSpeciesRelation.objects.count() == sum(len(e["species"]) for e in ENTRIES)
    assert list(HelpArticle.objects.values_list("slug", flat=True)) == [e["slug"] for e in ENTRIES]
    for entry in ENTRIES:
        res = client.get(reverse("articles:detail", kwargs={"slug": entry["slug"]}))
        assert res.status_code == 200
        body = res.context["body_html"]
        assert "<h2>" in body
        # 変換されずに残った Markdown の記号が無い
        text = re.sub(r"<[^>]+>", "", body)
        assert not re.search(r"\*\*|^#|^\||^- |^\d+\. ", text, re.M), entry["slug"]


def test_deleted_species_is_skipped(author):
    BonsaiSpecies.objects.filter(slug="kuromatsu").delete()
    load_seed_articles(author)
    article = HelpArticle.objects.get(slug="pine-year-guide")
    assert {s.slug for s in article.related_species.all()} == {"akamatsu", "goyomatsu"}
