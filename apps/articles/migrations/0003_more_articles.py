"""稼働中の DB に、追加したお役立ち記事と、既存の 3 本の修正を届ける。

初期データの記事は、記事が 1 件も無いときにしか投入されない（bootstrap）ため、
1 回だけここで補う。管理画面で編集した記事は変えず、削除済みの記事も戻さない。
"""

import hashlib
import json
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import migrations
from django.utils import timezone

SEED_DIR = Path(__file__).resolve().parent.parent / "seed_articles"
SLUGS = (
    "cutting-propagation",
    "seed-growing",
    "air-layering",
    "candle-cutting",
    "soil-and-pots",
    "tree-styles",
    "weak-tree-care",
    "travel-watering",
    "heat-and-typhoon",
    "small-space-bonsai",
    "tools-basics",
    "moss-and-surface",
)
# 直した記事の、直す前の本文の SHA-256。一致しなければ編集済みとみなす
REVISED = {
    "pine-year-guide": "8e971b7e3c0105f656396ef405bf891ce660eaf116dc80975597bfe6730eaf6f",
    "placement-summer-winter": "ec5062f31341e1f99316119ed66f4784dd0e31969b9c451f1e7e2eda0ce4c802",
    "repotting-basics": "123e71a3b5a81cf3c1efa8af06a38fb4e8c00c157acf8ece3a21327cadfc743e",
}


def _body(slug):
    return (SEED_DIR / f"{slug}.md").read_text(encoding="utf-8")


def add_articles(apps, schema_editor):
    alias = schema_editor.connection.alias

    def manager(app, name):
        return apps.get_model(app, name).objects.using(alias)

    articles = manager("articles", "HelpArticle")
    author = (
        manager(*settings.AUTH_USER_MODEL.split("."))
        .filter(is_superuser=True)
        .order_by("created_at")
        .first()
    )
    if author is None or not articles.exists():
        return  # 新しい DB。このあと bootstrap が全件を投入する
    for slug, body in list(articles.filter(slug__in=REVISED).values_list("slug", "body")):
        if hashlib.sha256(body.encode()).hexdigest() == REVISED[slug]:
            articles.filter(slug=slug).update(body=_body(slug))

    species = dict(manager("bonsai", "BonsaiSpecies").values_list("slug", "pk"))
    existing = set(articles.values_list("slug", flat=True))
    entries = {
        e["slug"]: e for e in json.loads((SEED_DIR / "index.json").read_text(encoding="utf-8"))
    }
    now = timezone.now()
    for order, slug in enumerate(SLUGS):
        # 後の版で初期データから外された記事は入れない
        if slug in existing or slug not in entries:
            continue
        entry = entries[slug]
        article = articles.create(
            slug=slug,
            title=entry["title"],
            summary=entry["summary"],
            body=_body(slug),
            category=entry["category"],
            is_featured=entry["featured"],
            status="published",
            author_id=author.pk,
            published_at=now - timedelta(minutes=order),
        )
        relations = manager("articles", "ArticleSpeciesRelation")
        relations.bulk_create(
            relations.model(article_id=article.pk, species_id=species[name], relevance=10)
            for name in entry["species"]
            if name in species
        )


class Migration(migrations.Migration):

    dependencies = [
        ("articles", "0002_helparticle_category_helparticle_is_featured_and_more"),
        ("accounts", "0005_ai_chat_access"),
        # 追加した品種にも関連付けられるよう、品種を先に入れる
        ("bonsai", "0007_expand_tasks"),
    ]

    operations = [
        migrations.RunPython(add_articles, migrations.RunPython.noop),
    ]
