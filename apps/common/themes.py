"""アプリの配色テーマ定義。

テーマは CSS 変数の組として ``static/css/src/input.css`` に定義されており、
``<html data-theme="...">`` で切り替わる。ここではその一覧（キー・表示名・
配色見本・読み込むフォント）と、リクエストからの解決ルールを持つ。

解決の優先順位: ``?theme=`` クエリ（プレビュー用）> ログインユーザーの設定 >
Cookie（未ログイン画面でも前回の選択を保つ）> 既定（標準）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from django.http import HttpRequest

THEME_COOKIE = "theme"
THEME_COOKIE_MAX_AGE = 60 * 60 * 24 * 365
DEFAULT_THEME = "standard"

GOOGLE_FONTS_BASE = "https://fonts.googleapis.com/css2?"


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    description: str
    color_scheme: str
    theme_color: str
    swatches: tuple[str, str, str, str]
    font_families: tuple[str, ...]

    @property
    def font_url(self) -> str:
        return f"{GOOGLE_FONTS_BASE}{'&'.join(self.font_families)}&display=swap"


_SANS = ("family=Inter:wght@400;500;600;700", "family=Noto+Sans+JP:wght@400;500;700")

THEMES: dict[str, Theme] = {
    "standard": Theme(
        key="standard",
        name="標準",
        description="白とグレーの地に千歳緑を 1 色だけ使い、盆栽の写真を引き立てます。",
        color_scheme="light",
        theme_color="#ffffff",
        swatches=("#ffffff", "#dedede", "#36563c", "#1b1b1b"),
        font_families=(
            "family=Roboto:wght@400;500;700",
            "family=Noto+Sans+JP:wght@400;500;700",
        ),
    ),
    "moss": Theme(
        key="moss",
        name="モス",
        description="淡い緑の地と大きめの角丸。",
        color_scheme="light",
        theme_color="#f6faf6",
        swatches=("#f6faf6", "#0d631b", "#a3f69c", "#181d1a"),
        font_families=_SANS,
    ),
    "editorial": Theme(
        key="editorial",
        name="和のエディトリアル",
        description="和紙色の地に明朝体の見出し。角丸は小さめです。",
        color_scheme="light",
        theme_color="#f6f5f0",
        swatches=("#f6f5f0", "#1d1c19", "#4b6b3a", "#d9d6cb"),
        font_families=(
            "family=Shippori+Mincho:wght@500;700",
            "family=Noto+Sans+JP:wght@400;500;700",
        ),
    ),
    "night": Theme(
        key="night",
        name="ナイトガーデン",
        description="深い緑黒の地に明るい緑の差し色。暗い場所で見やすいダーク配色です。",
        color_scheme="dark",
        theme_color="#0f1512",
        swatches=("#0f1512", "#182019", "#a3f69c", "#ecf2ea"),
        font_families=(
            "family=Inter+Tight:wght@600;700",
            "family=Zen+Kaku+Gothic+New:wght@400;500;700",
        ),
    ),
    "utility": Theme(
        key="utility",
        name="ユーティリティ",
        description="白地にはっきりした緑、小さめの角丸。",
        color_scheme="light",
        theme_color="#ffffff",
        swatches=("#ffffff", "#0f7b3f", "#e6f4ec", "#111111"),
        font_families=_SANS,
    ),
    "auto": Theme(
        key="auto",
        name="端末に合わせる",
        description="端末の表示設定が暗ければナイトガーデン、明るければモスになります。",
        color_scheme="light dark",
        theme_color="#f6faf6",
        swatches=("#f6faf6", "#0d631b", "#0f1512", "#a3f69c"),
        font_families=(*_SANS, "family=Zen+Kaku+Gothic+New:wght@400;500;700"),
    ),
}

THEME_CHOICES = [(theme.key, theme.name) for theme in THEMES.values()]


def get_theme(key: str | None) -> Theme:
    """キーからテーマを引く。未知のキーは既定テーマに倒す。"""
    if key in THEMES:
        return THEMES[key]
    return THEMES[DEFAULT_THEME]


def resolve_theme(request: HttpRequest) -> Theme:
    """リクエストに適用するテーマを決める（優先順位はモジュール docstring 参照）。"""
    preview = request.GET.get("theme")
    if preview in THEMES:
        return THEMES[preview]
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return get_theme(getattr(user, "theme", None))
    return get_theme(request.COOKIES.get(THEME_COOKIE))
