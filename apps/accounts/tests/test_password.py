"""ログイン画面の入口（Google・パスワード再設定）と、パスワード関連画面のテスト。"""

from __future__ import annotations

import re

import pytest
from django.urls import reverse

CONTACT_ADMIN = "パスワードを忘れたときは管理者に連絡してください"
NEW_PASSWORD = {"password1": "Str0ngPass!23", "password2": "Str0ngPass!23"}


def _html(res) -> str:
    """アプリ共通の見た目（base.html）で表示されていることを確かめて、本文を返す。"""
    assert res.status_code == 200
    html = res.content.decode()
    assert "css/tailwind.css" in html
    return html


@pytest.mark.parametrize("configured", [False, True])
def test_google_button_appears_only_when_configured(client, settings, configured):
    google = {"SCOPE": ["profile", "email"]}
    if configured:
        google["APP"] = {"client_id": "id", "secret": "secret", "key": ""}
    settings.SOCIALACCOUNT_PROVIDERS = {"google": google}
    html = _html(client.get(reverse("account_login")))
    assert ("Google でログイン" in html) is configured
    assert ("または" in html) is configured


@pytest.mark.parametrize("enabled", [True, False])
def test_reset_entrance_follows_mail_setting(client, settings, enabled):
    """メールを送れない本番では、届かない再設定メールを待たせない。"""
    settings.PASSWORD_RESET_ENABLED = enabled
    reset_url = reverse("account_reset_password")

    html = _html(client.get(reverse("account_login")))
    assert (f'href="{reset_url}"' in html) is enabled
    assert (CONTACT_ADMIN in html) is not enabled

    html = _html(client.get(reset_url))
    # 管理者がログのリンクから自分のパスワードを戻せるよう、直接開けばいつでも使える
    assert 'name="email"' in html
    assert ("サーバーのログに出ます" in html) is not enabled


def test_password_reset_flow(client, user, mailoutbox):
    res = client.post(reverse("account_reset_password"), {"email": user.email}, follow=True)
    assert "再設定用のメールを送りました" in _html(res)

    path = re.search(r"https?://[^/]+(/accounts/password/reset/key/\S+)", mailoutbox[0].body)[1]
    res = client.get(path, follow=True)
    assert 'name="password1"' in _html(res)
    res = client.post(res.request["PATH_INFO"], NEW_PASSWORD, follow=True)
    assert "パスワードを変更しました" in _html(res)
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD["password1"])

    # 使い終わったリンクからは、もう一度やり直せる
    html = _html(client.get(path, follow=True))
    assert "このリンクは使えません" in html
    assert f'href="{reverse("account_reset_password")}"' in html


def test_change_password_from_settings(client, user):
    client.force_login(user)
    url = reverse("account_change_password")
    html = _html(client.get(reverse("accounts:settings")))
    assert f'href="{url}"' in html
    assert "パスワードを変更" in html

    html = _html(client.get(url))
    next_url = re.search(r'name="next" value="([^"]+)"', html)[1]

    # 間違えても、入力したパスワードを画面に書き戻さない
    wrong = {"oldpassword": "wrong-password", **NEW_PASSWORD, "next": next_url}
    html = _html(client.post(url, wrong))
    assert "field-error" in html
    assert "wrong-password" not in html

    res = client.post(url, {**wrong, "oldpassword": "testpass1234"})
    assert res.url == reverse("accounts:settings")
    assert client.get(res.url).status_code == 200  # ログインしたまま
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD["password1"])


def test_user_without_password_can_set_one(client, user):
    """Google だけで登録した人は、今のパスワードを聞かれずに設定できる。"""
    user.set_unusable_password()
    user.save()
    client.force_login(user)
    url = reverse("account_set_password")
    html = _html(client.get(reverse("accounts:settings")))
    assert f'href="{url}"' in html
    assert "パスワードを設定" in html

    html = _html(client.get(reverse("account_change_password"), follow=True))
    assert 'name="oldpassword"' not in html
    res = client.post(url, {**NEW_PASSWORD, "next": reverse("accounts:settings")})
    assert res.url == reverse("accounts:settings")
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD["password1"])
