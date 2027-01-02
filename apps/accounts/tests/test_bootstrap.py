"""起動時の自動セットアップ（bootstrap コマンド）のテスト。"""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.core.management import call_command
from django.urls import reverse

from apps.articles.models import HelpArticle
from apps.bonsai.models import BonsaiSpecies
from apps.logs.models import Fertilizer
from apps.schedules.models import MonthlyAdvice

User = get_user_model()
PASSWORD = "Kuromatsu-2026-x"


@pytest.fixture
def admin_env(monkeypatch):
    monkeypatch.setenv("DJANGO_SUPERUSER_EMAIL", "Owner@Example.com")
    monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", PASSWORD)


def run() -> None:
    call_command("bootstrap", verbosity=0)


@pytest.mark.django_db
def test_first_run_prepares_everything(client, admin_env, settings):
    settings.ALLOWED_HOSTS = ["bonsai-management.onrender.com", "testserver"]
    run()

    assert BonsaiSpecies.objects.count() == 42
    assert MonthlyAdvice.objects.count() == 24
    assert HelpArticle.objects.count() == 24
    assert Fertilizer.objects.common().count() == 7
    assert "はじめての一鉢の選び方" in client.get(reverse("articles:list")).content.decode()
    assert Site.objects.get(pk=settings.SITE_ID).domain == "bonsai-management.onrender.com"

    # 作られた管理者で、通常のログイン画面からも管理画面へ入れる
    res = client.post(
        reverse("account_login"), {"login": "owner@example.com", "password": PASSWORD}
    )
    assert res.status_code == 302
    assert client.get(reverse("admin:index")).status_code == 200


@pytest.mark.django_db
def test_rerun_keeps_edits_and_password(admin_env):
    """スリープから復帰するたびに実行されるので、変更した内容を元に戻さない。"""
    run()
    BonsaiSpecies.objects.filter(slug="kuromatsu").update(name="黒松（変更済み）")
    MonthlyAdvice.objects.filter(month=1).delete()
    HelpArticle.objects.filter(slug="watering-basics").delete()
    admin = User.objects.get(is_superuser=True)
    admin.set_password("Changed-2026-pass")
    admin.save()

    run()

    assert BonsaiSpecies.objects.get(slug="kuromatsu").name == "黒松（変更済み）"
    assert not MonthlyAdvice.objects.filter(month=1).exists()
    assert not HelpArticle.objects.filter(slug="watering-basics").exists()
    assert User.objects.count() == 1
    admin.refresh_from_db()
    assert admin.check_password("Changed-2026-pass")


@pytest.mark.django_db
def test_existing_member_is_not_promoted(admin_env, capsys):
    """他人が先に同じメールで登録していても、その人を管理者にしない。"""
    member = User.objects.create_user("owner@example.com", "member-password")
    run()
    member.refresh_from_db()
    assert not member.is_superuser
    assert not User.objects.filter(is_superuser=True).exists()
    assert "管理者を作れません" in capsys.readouterr().err


@pytest.mark.django_db
def test_no_admin_without_env(monkeypatch):
    monkeypatch.delenv("DJANGO_SUPERUSER_EMAIL", raising=False)
    monkeypatch.delenv("DJANGO_SUPERUSER_PASSWORD", raising=False)
    run()
    assert not User.objects.exists()
    assert not HelpArticle.objects.exists()  # 執筆者がいないので、管理者ができるまで待つ


@pytest.mark.django_db
def test_shared_fertilizers_are_added_once_beside_personal_ones():
    """利用者が先に自分の肥料を登録していても共通分は入り、管理者の変更は元に戻らない。"""
    member = User.objects.create_user("member@example.com", "member-password")
    Fertilizer.objects.create(user=member, name="自分の肥料")
    run()
    assert Fertilizer.objects.count() == 8
    Fertilizer.objects.common().filter(name="骨粉").delete()
    run()
    assert Fertilizer.objects.count() == 7
