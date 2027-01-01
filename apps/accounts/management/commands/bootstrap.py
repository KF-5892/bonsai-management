"""本番の起動準備。コンテナが起動するたびに実行される（何度実行しても同じ結果になる）。

Render の無料プランには Shell が無く、手作業で createsuperuser や loaddata を実行できない。
そこで、初回に必要な作業をすべて起動時に自動で済ませる。
"""

from __future__ import annotations

import os
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.core.management import call_command
from django.core.management.base import BaseCommand

from apps.articles.models import HelpArticle
from apps.articles.seed import load_seed_articles
from apps.bonsai.models import BonsaiSpecies
from apps.logs.models import Fertilizer
from apps.schedules.models import MonthlyAdvice

SITE_NAME = "盆栽管理"
SEEDS = (
    (BonsaiSpecies.objects.all, "bonsai_species_seed", "樹種"),
    (MonthlyAdvice.objects.all, "monthly_advices_seed", "月ごとの助言"),
    # 利用者が個別に登録した肥料は数えない
    (Fertilizer.objects.common, "fertilizers_seed", "肥料"),
)


class Command(BaseCommand):
    help = "マイグレーション・初期データ・管理者の作成をまとめて行う（再実行しても安全）"

    def handle(self, *args: Any, **options: Any) -> None:
        call_command("migrate", interactive=False, verbosity=options["verbosity"])
        self._setup_site()
        self._load_seeds()
        self._create_admin()
        self._load_articles()

    def _setup_site(self) -> None:
        """メールの件名などに出るサイト名を、Django の初期値（example.com）から直す。"""
        hosts = [h for h in settings.ALLOWED_HOSTS if h != "*" and not h.startswith(".")]
        if hosts:
            Site.objects.filter(pk=settings.SITE_ID, domain="example.com").update(
                domain=hosts[0], name=SITE_NAME
            )

    def _load_seeds(self) -> None:
        """空のときだけ投入する。管理画面で直した内容を上書きしないため。"""
        for rows, fixture, label in SEEDS:
            if not rows().exists():
                call_command("loaddata", fixture, verbosity=0)
                self.stdout.write(f"初期データを登録しました: {label} {rows().count()} 件")

    def _create_admin(self) -> None:
        email = os.environ.get("DJANGO_SUPERUSER_EMAIL", "").strip().lower()
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "")
        users = get_user_model().objects
        if not email or not password or users.filter(is_superuser=True).exists():
            return
        if users.filter(email__iexact=email).exists():
            # 登録時にメールの持ち主か確認していないので、既存の利用者を管理者へ昇格させない
            self.stderr.write("管理者を作れません: 同じメールアドレスの利用者が既にいます")
            return
        users.create_superuser(email=email, password=password)
        self.stdout.write("管理者を作成しました")

    def _load_articles(self) -> None:
        """記事が 1 件も無いときだけ投入する。執筆者が必須なので、管理者ができてから行う。"""
        if HelpArticle.objects.exists():
            return
        author = get_user_model().objects.filter(is_superuser=True).order_by("created_at").first()
        if author is not None:
            self.stdout.write(
                f"初期データを登録しました: お役立ち記事 {load_seed_articles(author)} 件"
            )
