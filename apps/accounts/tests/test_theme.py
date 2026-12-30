"""配色テーマ（設定 > テーマ）のテスト。"""

from __future__ import annotations

import re

from django.conf import settings
from django.urls import reverse

from apps.common.themes import DEFAULT_THEME, THEME_COOKIE, THEMES


def test_default_theme_applied_to_html(client, user):
    client.force_login(user)
    html = client.get(reverse("bonsai:home")).content.decode()
    assert f'data-theme="{DEFAULT_THEME}"' in html
    assert '<meta name="color-scheme" content="light">' in html


def test_theme_page_lists_all_themes(client, user):
    client.force_login(user)
    res = client.get(reverse("accounts:theme"))
    assert res.status_code == 200
    html = res.content.decode()
    for theme in THEMES.values():
        assert theme.name in html
        assert f'value="{theme.key}"' in html


def test_choosing_theme_saves_user_and_cookie(client, user):
    client.force_login(user)
    res = client.post(reverse("accounts:theme"), {"theme": "night"})
    assert res.status_code == 302
    assert res.cookies[THEME_COOKIE].value == "night"

    user.refresh_from_db()
    assert user.theme == "night"

    html = client.get(reverse("bonsai:home")).content.decode()
    assert 'data-theme="night"' in html
    assert '<meta name="color-scheme" content="dark">' in html
    assert "Zen+Kaku+Gothic+New" in html  # テーマ固有のフォントを読み込む


def test_unknown_theme_is_rejected(client, user):
    client.force_login(user)
    res = client.post(reverse("accounts:theme"), {"theme": "neon"})
    assert res.status_code == 302
    user.refresh_from_db()
    assert user.theme == DEFAULT_THEME


def test_cookie_applies_to_anonymous_pages(client):
    """ログイン画面でも、前回この端末で選んだテーマが使われる。"""
    client.cookies[THEME_COOKIE] = "editorial"
    html = client.get(reverse("account_login")).content.decode()
    assert 'data-theme="editorial"' in html
    assert "Shippori+Mincho" in html


def test_query_parameter_previews_theme(client, user):
    client.force_login(user)
    html = client.get(reverse("bonsai:home"), {"theme": "utility"}).content.decode()
    assert 'data-theme="utility"' in html
    # プレビューは保存されない
    user.refresh_from_db()
    assert user.theme == DEFAULT_THEME


def test_settings_shows_current_theme(client, user):
    user.theme = "editorial"
    user.save(update_fields=["theme"])
    client.force_login(user)
    html = client.get(reverse("accounts:settings")).content.decode()
    assert "和のエディトリアル" in html
    assert reverse("accounts:theme") in html


def test_theme_page_loads_fonts_of_every_theme(client, user):
    """選んだ瞬間に書体もプレビューできるよう、選択画面だけは全テーマのフォントを読む。"""
    client.force_login(user)
    html = client.get(reverse("accounts:theme")).content.decode()
    for family in ("Shippori+Mincho", "Zen+Kaku+Gothic+New", "Inter"):
        assert family in html


def test_every_theme_defines_every_token():
    """色や角丸の定義が欠けたテーマでは、その色が透明になるなどして画面が崩れる。"""
    config = (settings.BASE_DIR / "tailwind.config.js").read_text(encoding="utf-8")
    css = (settings.BASE_DIR / "static" / "css" / "src" / "input.css").read_text(encoding="utf-8")
    token_list = re.search(r"const colorTokens = \[(.*?)\];", config, re.DOTALL)
    assert token_list is not None
    expected = {f"--c-{token}" for token in re.findall(r'"([\w-]+)"', token_list[1])}
    expected |= set(re.findall(r"var\((--[\w-]+)\)", config))
    defined = set()
    for selectors, body in re.findall(r"([^{}]*)\{([^{}]*--c-background:[^{}]*)\}", css):
        keys = set(re.findall(r'\[data-theme="(\w+)"\]', selectors))
        assert expected <= set(re.findall(r"(--[\w-]+):", body)), keys
        defined |= keys
    assert defined == set(THEMES)
