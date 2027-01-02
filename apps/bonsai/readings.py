"""品種の読み・別名。検索・AI 相談・品種の並び順で使う。

slug ごとに、ひらがなの読みを先頭に、続けて別名・別の表記を書く。

- 検索は部分一致なので、ほかの品種の読みを含む別名は書かない
  （桜に「ふじざくら」と書くと、「ふじ」で桜も出てしまう）
- 楓の「紅葉」は、葉が色づくことを書いたメモと区別できないので書かない
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from django.db.models import Q

from .models import BonsaiSpecies, SpeciesCategory

READINGS: dict[str, tuple[str, ...]] = {
    # 針葉樹
    "kuromatsu": ("くろまつ", "おまつ", "雄松"),
    "akamatsu": ("あかまつ", "めまつ", "雌松"),
    "goyomatsu": ("ごようまつ", "五葉"),
    "shinpaku": ("しんぱく", "みやまびゃくしん", "びゃくしん", "いぶき"),
    "toshou": ("としょう", "ねずみさし", "ねず"),
    "sugi": ("すぎ",),
    "hinoki": ("ひのき", "桧"),
    "ezomatsu": ("えぞまつ", "あかえぞまつ", "赤蝦夷松"),
    "ichii": ("いちい", "おんこ", "一位"),
    "karamatsu": ("からまつ", "唐松", "落葉松"),
    # 広葉樹
    "kaede": ("かえで", "もみじ", "いろはもみじ", "やまもみじ", "椛"),
    "toukaede": ("とうかえで",),
    "keyaki": ("けやき", "欅"),
    "nirekeyaki": ("にれけやき", "あきにれ", "楡欅", "秋楡"),
    "buna": ("ぶな", "橅"),
    "ichou": ("いちょう", "銀杏", "公孫樹"),
    "himeshara": ("ひめしゃら", "姫沙羅"),
    "iwashide": ("いわしで", "しで", "そろ", "岩四手"),
    "hazenoki": ("はぜのき", "はぜ", "櫨"),
    "natsuzuta": ("なつづた", "なつずた", "つた", "夏蔦", "蔦"),
    "gajumaru": ("がじゅまる", "榕樹"),
    # 花物
    "sakura": ("さくら", "櫻"),
    "ume": ("うめ",),
    "fuji": ("ふじ",),
    "satsuki": ("さつき", "皐月"),
    "sarusuberi": ("さるすべり", "百日紅"),
    "sazanka": ("さざんか",),
    "tsubaki": ("つばき", "やぶつばき"),
    "roubai": ("ろうばい", "蠟梅", "臘梅"),
    "choujubai": ("ちょうじゅばい",),
    "boke": ("ぼけ", "木瓜"),
    "kuchinashi": ("くちなし", "梔子"),
    "hakuchouge": ("はくちょうげ", "白丁花"),
    # 実物
    "himeringo": ("ひめりんご", "いぬりんご", "姫林檎"),
    "pyracantha": ("ぴらかんさ", "ぴらかんさす", "ときわさんざし"),
    "rouyagaki": ("ろうやがき", "ろうあがき", "つくばねがき"),
    "umemodoki": ("うめもどき", "梅擬"),
    "karin": ("かりん", "花梨"),
    "mayumi": ("まゆみ", "真弓", "檀"),
    "tsuruumemodoki": ("つるうめもどき", "蔓梅擬"),
    "zakuro": ("ざくろ", "石榴", "柘榴"),
    "kinzu": ("きんず", "まめきんかん", "金豆"),
}

_TO_HIRAGANA = {code: code - 0x60 for code in range(ord("ァ"), ord("ヶ") + 1)}


def normalize(text: str) -> str:
    """比べるために、カタカナをひらがなにし、全角・大文字・空白の違いをなくす。"""
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"\s+", "", text).translate(_TO_HIRAGANA)


def contains(text: str, query: str) -> bool:
    """表記の違いをそろえた部分一致。かな 1 文字は多くの言葉に当たるので一致にしない。"""
    key = normalize(query)
    return bool(key) and not re.fullmatch(r"[ぁ-ゖー]", key) and key in normalize(text)


def species_q(query: str, prefix: str = "") -> Q:
    """品種の名前・読み・別名に ``query`` を含む条件。``prefix`` は品種までの関連名。"""
    slugs = [
        slug for slug, names in READINGS.items() if any(contains(name, query) for name in names)
    ]
    return Q(**{f"{prefix}name__icontains": query}) | Q(**{f"{prefix}slug__in": slugs})


def find_species(name: str) -> tuple[BonsaiSpecies | None, list[BonsaiSpecies]]:
    """名前・読み・別名・slug・学名がちょうど一致する品種と、無いときの近い候補を返す。

    部分一致は候補に挙げるだけにする（「松」で五葉松、のような取り違えを防ぐ）。
    """
    key = normalize(name)
    species = list(BonsaiSpecies.objects.all())
    exact = [item for item in species if normalize(item.name) == key] or [
        item for item in species if key in map(normalize, _other_names(item))
    ]
    if len(exact) == 1:
        return exact[0], []
    return None, exact or [
        item
        for item in species
        if any(contains(text, name) for text in (item.name, *_other_names(item)))
    ]


def _other_names(species: BonsaiSpecies) -> list[str]:
    names = (*READINGS.get(species.slug, ()), species.slug, species.scientific_name)
    return [name for name in names if name]


def group_by_category(
    species: Iterable[BonsaiSpecies],
) -> list[tuple[str, list[BonsaiSpecies]]]:
    """品種をカテゴリごとにまとめ、その中を読み順に並べる。品種の無いカテゴリは省く。"""
    ordered = sorted(species, key=lambda item: READINGS.get(item.slug, (normalize(item.name),))[0])
    groups = [
        (str(label), [item for item in ordered if item.category == value])
        for value, label in SpeciesCategory.choices
    ]
    return [(label, items) for label, items in groups if items]
