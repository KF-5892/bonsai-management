"""育て方の資料（品種情報と記事）を、画面にそのまま出せる段落に分ける。

AI に育て方の文章を書かせると、指示しても一般知識が混ざる。そこで AI には段落の番号だけを
選ばせ、画面にはアプリの原文を出す。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.urls import reverse

from apps.articles.models import HelpArticle
from apps.bonsai.models import BonsaiSpecies


@dataclass(slots=True, frozen=True)
class Passage:
    source: str  # 画面に出す資料の名前
    url: str
    heading: str
    text: str


def species_passages(species: BonsaiSpecies) -> list[Passage]:
    rows = [("特徴", species.description)]
    rows += [
        (
            f"{task.month}月{task.get_period_display() or ''} {task.get_task_type_display()}",
            task.description,
        )
        for task in species.tasks.all()
    ]
    rows += [("見ごろ（関東〜九州の平野部）", str(item)) for item in species.viewings.all()]
    url = reverse("bonsai:species_detail", args=[species.slug])
    return [
        Passage(f"品種: {species.name}", url, heading, text.strip())
        for heading, text in rows
        if text.strip()
    ]


def article_passages(article: HelpArticle) -> list[Passage]:
    """Markdown の本文を、空行で区切られた段落・箇条書き・表ごとに分ける。"""
    url = reverse("articles:detail", args=[article.slug])
    passages, heading = [], ""
    for block in re.split(r"\n\s*\n", article.body.replace("\r\n", "\n")):
        lines = block.strip().split("\n")
        while lines and (found := re.match(r"#{1,6}\s+(.+)", lines[0])):
            heading = _plain(found[1])
            lines.pop(0)
        text = _table(lines) or _plain("\n".join(lines))
        if text:
            passages.append(Passage(f"記事: {article.title}", url, heading, text))
    return passages


def _plain(text: str) -> str:
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    return re.sub(r"^(\s*)[-*+] +", r"\1・", text, flags=re.MULTILINE).strip()


def _table(lines: list[str]) -> str:
    """表は、1 行ずつ「・春（3〜4 月）: 植え替え」の形にする。表でなければ空文字。"""
    if len(lines) < 3 or not re.fullmatch(r"[\s|:-]+", lines[1]):
        return ""
    rows = [
        [_plain(cell) for cell in line.strip().strip("|").split("|")]
        for line in [lines[0], *lines[2:]]
    ]
    names = rows[0]
    if len(names) == 2:
        return "\n".join(f"・{': '.join(row)}" for row in rows[1:])
    return "\n".join(
        f"・{row[0]}: "
        + "、".join(
            f"{name} {cell}" for name, cell in zip(names[1:], row[1:], strict=False) if cell
        )
        for row in rows[1:]
    )
