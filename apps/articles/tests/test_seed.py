"""初期データの記事のテスト。"""

from __future__ import annotations

import hashlib
import json
import re
from importlib import import_module
from types import SimpleNamespace

import pytest
from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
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


def test_new_articles_reach_a_running_database(author, monkeypatch):
    """記事がある DB には追加分だけが入り、編集・削除した記事は変わらない。"""
    migration = import_module("apps.articles.migrations.0003_more_articles")

    def run():
        migration.add_articles(django_apps, SimpleNamespace(connection=connection))

    run()
    assert not HelpArticle.objects.exists()  # 空の DB は bootstrap に任せる

    load_seed_articles(author)
    HelpArticle.objects.filter(slug__in=migration.SLUGS[1:]).delete()
    HelpArticle.objects.filter(slug="watering-basics").delete()
    HelpArticle.objects.filter(slug=migration.SLUGS[0]).update(title="編集した題名")
    run()
    assert HelpArticle.objects.count() == 12  # 管理者がいなければ何もしない

    # 初期データのままの本文は新しくなり、編集済みの本文は変わらない
    revised, edited = list(migration.REVISED)[:2]
    old = "直す前の本文"
    monkeypatch.setitem(migration.REVISED, revised, hashlib.sha256(old.encode()).hexdigest())
    HelpArticle.objects.filter(slug=revised).update(body=old)
    HelpArticle.objects.filter(slug=edited).update(body="管理者の本文")

    author.is_superuser = True
    author.save()
    for _ in range(2):
        run()
    assert HelpArticle.objects.count() == 23
    assert HelpArticle.objects.get(slug=migration.SLUGS[0]).title == "編集した題名"
    assert not HelpArticle.objects.filter(slug="watering-basics").exists()
    assert HelpArticle.objects.get(slug=revised).body == migration._body(revised)
    assert HelpArticle.objects.get(slug=edited).body == "管理者の本文"
    added = HelpArticle.objects.get(slug="candle-cutting")
    assert added.is_published
    assert {s.slug for s in added.related_species.all()} == {"kuromatsu", "akamatsu", "goyomatsu"}
