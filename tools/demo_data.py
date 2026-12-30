"""デモデータの投入。

``demo@example.com`` に、全画面をひととおり確認できる量のデータを入れる。
既にあるものは作り直さず足りない分だけ足すので、何度実行しても重複しない
（ほかのユーザーのデータにも触らない）。

- 静的プレビュー生成（``tools/export_static_preview.py``）から呼ばれる
- 手元の DB に入れるだけなら
  ``uv run python tools/export_static_preview.py --seed-only``

呼び出し側で ``django.setup()`` を済ませておくこと。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "demo-preview-pass"  # noqa: S105

# (名前, 品種 slug（None は品種未設定）, 健康状態, 入手日, メモ, タグ)
PLANT_SPECS: list[tuple[str, str | None, str, date, str, list[str]]] = [
    (
        "黒松 太郎",
        "kuromatsu",
        "good",
        date(2021, 5, 10),
        "実生3年。芽摘みで樹勢を調整中。",
        ["ベランダ"],
    ),
    (
        "もみじ 花子",
        "kaede",
        "watch",
        date(2022, 3, 20),
        "葉やけ気味。半日陰に移動して様子見。",
        ["ベランダ"],
    ),
    (
        "五葉松 次郎",
        "goyomatsu",
        "good",
        date(2020, 11, 1),
        "棚の主役。針金で枝順を整えた。",
        ["棚上"],
    ),
    (
        "梅 一郎",
        "ume",
        "good",
        date(2019, 2, 11),
        "白の一重。毎年よく咲く。花後に強めに剪定する。",
        ["棚上", "花もの"],
    ),
    (
        "梅 小梅",
        "ume",
        "good",
        date(2024, 1, 20),
        "紅梅の若木。まだ花数は少ない。",
        ["ベランダ", "花もの"],
    ),
    (
        "桜 さくら",
        "sakura",
        "watch",
        date(2023, 4, 2),
        "旭山桜。根詰まり気味なので来春に植え替える。",
        ["花もの"],
    ),
    (
        "姫りんご 紅玉",
        "himeringo",
        "good",
        date(2022, 10, 15),
        "受粉用にもう 1 鉢ほしい。実は 5 個まで残す。",
        ["実もの"],
    ),
    (
        "藤 むらさき",
        "fuji",
        "good",
        date(2021, 4, 25),
        "腰水で夏越し。花房は 20cm ほど。",
        ["花もの"],
    ),
    (
        "サツキ 皐",
        "satsuki",
        "good",
        date(2020, 6, 1),
        "花後すぐに刈り込む。酸性の用土を使う。",
        ["棚上", "花もの"],
    ),
    (
        "サルスベリ 百日",
        "sarusuberi",
        "poor",
        date(2023, 8, 12),
        "うどんこ病が出た。風通しのよい場所へ移動。",
        ["花もの"],
    ),
    (
        "ピラカンサ 橙",
        "pyracantha",
        "good",
        date(2022, 11, 3),
        "実付きがよい。鳥に食べられないようネットをかける。",
        ["実もの"],
    ),
    (
        "椿 侘助",
        "tsubaki",
        "good",
        date(2021, 12, 18),
        "蕾が多すぎる年は半分に減らす。",
        ["花もの"],
    ),
    (
        "ケヤキ 箒",
        "keyaki",
        "good",
        date(2018, 3, 3),
        "ほうき立ち。芽摘みで小枝を増やしている。",
        ["棚上"],
    ),
    ("真柏 仙人", "shinpaku", "good", date(2017, 10, 10), "舎利とジンが見どころ。", ["棚上"]),
    (
        "名無しの実生",
        None,
        "watch",
        date(2025, 5, 5),
        "庭に生えていた実生苗。品種がまだ分からない。",
        [],
    ),
]

TAG_COLORS = {"ベランダ": "#4CAF50", "棚上": "#8D6E63", "花もの": "#D81B60", "実もの": "#EF6C00"}

# (名前, 何日前, キャプション, 背景色, 葉・花の色)
PHOTO_SPECS: list[tuple[str, int, str, tuple[int, int, int], tuple[int, int, int]]] = [
    ("黒松 太郎", 540, "入手直後", (120, 150, 110), (58, 110, 62)),
    ("黒松 太郎", 240, "半年後の姿", (90, 140, 95), (58, 110, 62)),
    ("黒松 太郎", 20, "芽摘み後", (60, 120, 80), (40, 96, 52)),
    ("もみじ 花子", 380, "去年の紅葉", (222, 214, 200), (196, 62, 44)),
    ("もみじ 花子", 150, "新緑", (214, 226, 214), (112, 168, 72)),
    ("もみじ 花子", 6, "色づき始め", (226, 216, 200), (214, 108, 48)),
    ("梅 一郎", 290, "満開", (212, 222, 232), (240, 232, 236)),
    ("梅 一郎", 240, "花後の剪定", (212, 222, 232), (120, 150, 96)),
    ("梅 小梅", 285, "初めての花", (220, 220, 228), (214, 84, 120)),
    ("桜 さくら", 235, "七分咲き", (208, 224, 236), (244, 196, 212)),
    ("姫りんご 紅玉", 225, "白い花", (214, 226, 222), (236, 240, 232)),
    ("姫りんご 紅玉", 30, "実が色づいた", (226, 220, 206), (198, 48, 44)),
    ("藤 むらさき", 215, "花房が伸びた", (220, 222, 232), (150, 118, 196)),
    ("サツキ 皐", 180, "満開", (214, 226, 216), (228, 92, 136)),
    ("ピラカンサ 橙", 25, "実が鈴なり", (224, 222, 208), (232, 120, 32)),
    ("ケヤキ 箒", 12, "黄葉", (222, 222, 210), (212, 164, 48)),
]

# (盆栽, 作業種別, タイトル, 繰り返し, 繰り返しルール, 次回予定（今月の何日。0 は今日）, メモ)
SCHEDULE_SPECS: list[tuple[str, str, str, str, dict[str, Any], int, str]] = [
    ("黒松 太郎", "watering", "黒松の水やり", "daily", {"interval": 1}, 0, "朝夕の2回。"),
    (
        "もみじ 花子",
        "fertilizing",
        "もみじの置き肥",
        "monthly",
        {"interval": 1, "bymonthday": 1},
        3,
        "",
    ),
    (
        "梅 一郎",
        "pruning",
        "梅の徒長枝の整理",
        "none",
        {},
        8,
        "花芽を確かめてから、花芽のない徒長枝を切る。",
    ),
    (
        "サツキ 皐",
        "pest_control",
        "サツキの消毒",
        "monthly",
        {"interval": 1},
        12,
        "グンバイムシの予防。葉裏までかける。",
    ),
    (
        "姫りんご 紅玉",
        "other",
        "姫りんごの実を外す",
        "none",
        {},
        18,
        "樹が疲れるので、鑑賞が済んだら実を取る。",
    ),
    ("真柏 仙人", "unwiring", "真柏の針金を外す", "none", {}, 22, "食い込み始めた枝から順に外す。"),
    ("椿 侘助", "observation", "椿の蕾を数える", "none", {}, 25, "1 枝 1 蕾を目安に摘蕾する。"),
    (
        "ケヤキ 箒",
        "pruning",
        "ケヤキの落葉後の剪定",
        "yearly",
        {"interval": 1},
        27,
        "ほうき立ちの輪郭からはみ出す枝を切り戻す。",
    ),
]

# (盆栽, 主の作業種別, 何日前, 天気, 気温, メモ, 状態評価(1〜5), 追加項目)
# 追加項目: extra=追加の作業種別 / fertilizer=肥料名 / amount=肥料の量 /
#           pesticides=薬剤名 / purposes=消毒の目的 / dilution / spreader / target
LOG_SPECS: list[tuple[str, str, int, str, float, str, int, dict[str, Any]]] = [
    # --- 直近 2 週間 ---
    ("黒松 太郎", "watering", 1, "sunny", 12.5, "たっぷり灌水。", 4, {}),
    ("梅 一郎", "observation", 1, "sunny", 12.0, "花芽がふくらんできた。今年は数が多い。", 5, {}),
    (
        "ピラカンサ 橙",
        "observation",
        2,
        "cloudy",
        11.0,
        "実が真っ赤。防鳥ネットをかけ直した。",
        5,
        {},
    ),
    (
        "もみじ 花子",
        "fertilizing",
        3,
        "cloudy",
        13.0,
        "置き肥を交換。",
        4,
        {"fertilizer": "自家製油かす", "amount": "3粒"},
    ),
    ("椿 侘助", "watering", 4, "sunny", 14.0, "蕾が乾かないよう、鉢土を確かめて灌水。", 4, {}),
    ("黒松 太郎", "bud_pinching", 5, "cloudy", 13.0, "強い芽を元から摘んだ。", 5, {}),
    ("ケヤキ 箒", "observation", 6, "sunny", 15.0, "黄葉が見ごろ。落葉を待って剪定する。", 4, {}),
    ("もみじ 花子", "observation", 8, "sunny", 16.0, "葉先が少し茶色い。風通しを改善。", 3, {}),
    (
        "姫りんご 紅玉",
        "observation",
        9,
        "sunny",
        15.5,
        "実が 5 個残った。色づきは去年より良い。",
        5,
        {},
    ),
    ("五葉松 次郎", "wiring", 12, "cloudy", 14.0, "下枝にアルミ線をかけた。", 4, {}),
    ("真柏 仙人", "jin_shari", 13, "sunny", 16.0, "舎利を磨いて石灰硫黄合剤を塗った。", 4, {}),
    # --- 秋 ---
    (
        "サルスベリ 百日",
        "pest_control",
        24,
        "cloudy",
        17.0,
        "うどんこ病が広がったので殺菌剤を散布。",
        2,
        {
            "pesticides": ["殺菌剤（水和剤）の例"],
            "purposes": ["fungicide"],
            "dilution": "1000倍",
            "spreader": True,
            "target": "うどんこ病",
        },
    ),
    (
        "五葉松 次郎",
        "defoliation",
        28,
        "sunny",
        17.5,
        "古葉を抜いて内部に日を入れた。",
        4,
        {"extra": ["pruning"]},
    ),
    (
        "サツキ 皐",
        "fertilizing",
        35,
        "cloudy",
        19.0,
        "秋の置き肥。",
        4,
        {"fertilizer": "自家製油かす", "amount": "4粒"},
    ),
    ("藤 むらさき", "pruning", 40, "sunny", 20.0, "伸びたつるを 2 芽残して切った。", 4, {}),
    (
        "梅 小梅",
        "fertilizing",
        45,
        "sunny",
        21.0,
        "花芽を充実させるためリン酸多めの肥料を置いた。",
        4,
        {"fertilizer": "標準固形肥料（共通）", "amount": "2粒"},
    ),
    (
        "真柏 仙人",
        "wiring",
        55,
        "cloudy",
        22.0,
        "差し枝を下げ、芯を少し起こした。",
        4,
        {"extra": ["pruning"]},
    ),
    (
        "桜 さくら",
        "observation",
        62,
        "rainy",
        21.0,
        "鉢底から根が出ている。来春に植え替える。",
        3,
        {},
    ),
    (
        "黒松 太郎",
        "fertilizing",
        70,
        "sunny",
        24.0,
        "秋肥を開始。",
        4,
        {"fertilizer": "自家製油かす", "amount": "5粒"},
    ),
    # --- 夏 ---
    (
        "サルスベリ 百日",
        "observation",
        95,
        "sunny",
        31.0,
        "開花は少なめ。葉に白い粉が出始めた。",
        2,
        {},
    ),
    ("藤 むらさき", "watering", 100, "sunny", 33.0, "腰水にして水切れを防ぐ。", 4, {}),
    (
        "もみじ 花子",
        "leaf_misting",
        105,
        "sunny",
        34.0,
        "夕方に葉水。葉やけが出たので半日陰へ。",
        3,
        {"extra": ["watering"]},
    ),
    (
        "サツキ 皐",
        "pest_control",
        118,
        "cloudy",
        29.0,
        "葉裏にグンバイムシ。殺虫剤を散布。",
        3,
        {
            "pesticides": ["殺虫剤（乳剤）の例"],
            "purposes": ["insecticide"],
            "dilution": "1000倍",
            "spreader": True,
            "target": "グンバイムシ",
        },
    ),
    (
        "黒松 太郎",
        "bud_pinching",
        150,
        "sunny",
        27.0,
        "芽切り。弱い芽から 1 週間ずつずらした。",
        4,
        {},
    ),
    (
        "ケヤキ 箒",
        "defoliation",
        160,
        "cloudy",
        26.0,
        "葉刈りで小枝を増やす。",
        4,
        {"extra": ["bud_pinching"]},
    ),
    ("サツキ 皐", "pruning", 172, "cloudy", 25.0, "花後の刈り込み。花がらも全部取った。", 4, {}),
    ("サツキ 皐", "observation", 180, "sunny", 24.0, "満開。写真を撮った。", 5, {}),
    # --- 春 ---
    ("姫りんご 紅玉", "other", 190, "sunny", 22.0, "摘果して 5 個に絞った。", 4, {}),
    (
        "黒松 太郎",
        "pest_control",
        200,
        "cloudy",
        20.0,
        "新芽にアブラムシ。殺虫剤と殺菌剤を混ぜて散布。",
        3,
        {
            "pesticides": ["殺虫剤（乳剤）の例", "殺菌剤（水和剤）の例"],
            "purposes": ["insecticide", "fungicide"],
            "dilution": "1000倍",
            "spreader": True,
            "target": "アブラムシ",
        },
    ),
    ("藤 むらさき", "observation", 215, "sunny", 21.0, "花房が伸びて見ごろ。", 5, {}),
    ("姫りんご 紅玉", "observation", 225, "sunny", 18.0, "開花。筆で人工授粉した。", 5, {}),
    ("桜 さくら", "observation", 235, "sunny", 16.0, "七分咲き。雨に当てないよう軒下へ。", 4, {}),
    (
        "梅 一郎",
        "pruning",
        240,
        "cloudy",
        14.0,
        "花後の剪定。各枝 2〜3 芽を残して切り戻した。",
        4,
        {"extra": ["fertilizing"]},
    ),
    ("ケヤキ 箒", "repotting", 248, "cloudy", 13.0, "根を 1/3 切り詰めて同じ鉢に戻した。", 4, {}),
    (
        "もみじ 花子",
        "repotting",
        255,
        "sunny",
        12.0,
        "芽出し前に植え替え。赤玉 7：桐生砂 3。",
        4,
        {"extra": ["pruning"]},
    ),
    ("梅 小梅", "observation", 285, "sunny", 9.0, "初めて 3 輪咲いた。", 5, {}),
    ("梅 一郎", "observation", 290, "sunny", 8.0, "満開。香りが強い。", 5, {}),
    # --- 冬 ---
    (
        "真柏 仙人",
        "pest_control",
        310,
        "sunny",
        6.0,
        "冬季消毒。石灰硫黄合剤を全体に散布。",
        4,
        {
            "pesticides": ["石灰硫黄合剤"],
            "purposes": ["dormant"],
            "dilution": "30倍",
            "spreader": False,
        },
    ),
    (
        "黒松 太郎",
        "pest_control",
        310,
        "sunny",
        6.0,
        "冬季消毒。",
        4,
        {
            "pesticides": ["石灰硫黄合剤"],
            "purposes": ["dormant"],
            "dilution": "30倍",
            "spreader": False,
        },
    ),
    (
        "椿 侘助",
        "observation",
        320,
        "cloudy",
        7.0,
        "咲き始め。蕾を半分に減らしておいて正解だった。",
        5,
        {},
    ),
    ("五葉松 次郎", "unwiring", 335, "sunny", 9.0, "食い込みかけた針金を外した。", 4, {}),
    # --- 植え替え履歴（数年分） ---
    ("黒松 太郎", "repotting", 620, "sunny", 13.0, "根詰まり気味。ひと回り大きい鉢へ。", 4, {}),
    ("梅 一郎", "repotting", 600, "cloudy", 14.0, "花後に植え替え。古土を半分落とした。", 4, {}),
    (
        "五葉松 次郎",
        "repotting",
        980,
        "sunny",
        12.0,
        "3 年ぶり。菌根菌の付いた古土を少し戻した。",
        4,
        {},
    ),
    ("真柏 仙人", "repotting", 990, "cloudy", 13.0, "根張りを見せるため浅鉢に替えた。", 4, {}),
    ("黒松 太郎", "repotting", 1350, "sunny", 14.0, "苗ポットから駄温鉢へ。", 3, {}),
]

# (slug, タイトル, 要約, 本文, 関連品種 slug, カテゴリ, 特集)
ARTICLE_SPECS: list[tuple[str, str, str, str, str | None, str, bool]] = [
    (
        "bonsai-watering-basics",
        "盆栽の水やり入門",
        "盆栽管理で最も大切な日課が水やりです。",
        "## 基本\n\n- 土の表面が乾いたらたっぷりと\n- 朝夕の2回が目安\n\n### 季節の注意\n\n夏場は乾きやすいので回数を増やします。",
        "kuromatsu",
        "tips",
        True,
    ),
    (
        "repotting-guide",
        "植え替えの基本とタイミング",
        "2〜3年に一度の植え替えで根詰まりを防ぎます。",
        "## 適期\n\n芽が動き出す直前の春が基本です。\n\n```\n古い土を1/3落とす\n```\n",
        None,
        "tips",
        False,
    ),
    (
        "pest-control",
        "病害虫の予防と対策",
        "早期発見・早期対処が肝心です。",
        "## よくある害虫\n\n| 害虫 | 対策 |\n|---|---|\n| アブラムシ | 薬剤散布 |\n| ハダニ | 葉水 |\n",
        "kaede",
        "pest",
        False,
    ),
    (
        "ume-pruning-after-flowering",
        "梅は花が終わったらすぐ切る",
        "来年の花芽は夏に作られます。花後の剪定が翌年の花数を決めます。",
        "## なぜ花後なのか\n\n梅の花芽は 7〜8 月に分化します。花が終わったらすぐに切り戻し、"
        "新しい枝を伸ばす時間を確保します。\n\n## 切り方\n\n- 各枝 2〜3 芽を残す\n- 外向きの芽の上で切る\n"
        "- 秋は花芽のない徒長枝だけを整理する\n",
        "ume",
        "species_guide",
        False,
    ),
    (
        "fruiting-bonsai-tips",
        "実もの盆栽に実を付けるコツ",
        "姫りんごやピラカンサは、受粉と摘果で実付きが変わります。",
        "## 受粉\n\n姫りんごは 1 本では実が付きにくいので、別の品種を近くに置くか人工授粉をします。\n\n"
        "## 摘果\n\n実を付けすぎると翌年の花が減ります。鉢の大きさに合わせて数を絞りましょう。\n\n"
        "## 鑑賞のあと\n\n樹を休ませるため、年内には実を外します。\n",
        "himeringo",
        "species_guide",
        False,
    ),
    (
        "winter-protection",
        "冬越しの準備",
        "寒さに弱い樹種は霜と寒風から守ります。",
        "## 置き場所\n\n- 軒下やムロに取り込む\n- 鉢土が凍る地域では鉢を発泡スチロール箱に入れる\n\n"
        "## 水やり\n\n回数は減らしますが、乾かしきらないように午前中に与えます。\n\n"
        "## 冬季消毒\n\n落葉後に石灰硫黄合剤を散布して越冬する病害虫を減らします。\n",
        None,
        "tips",
        False,
    ),
    (
        "autumn-colors-gallery",
        "紅葉の楽しみ方",
        "もみじ・ケヤキの色づきを良くする夏の管理。",
        "## 色づきを決めるもの\n\n- 夏に葉を傷めない（葉やけ・水切れを防ぐ）\n- 秋は日によく当て、夜温を下げる\n"
        "- 肥料は 9 月までに切り上げる\n",
        "kaede",
        "gallery",
        False,
    ),
]

# 過去の月の ToDo を完了扱いにする割合（何か月前: 10 件中の完了数）。月末レビュー・年間の確認用
PAST_COMPLETION_RATES = {1: 8, 2: 9, 3: 6, 4: 10, 5: 7, 6: 8}
# 今月の ToDo のうち完了扱いにする割合（10 件中）
CURRENT_COMPLETION_RATE = 4
# 今月の ToDo のうち「処理中」にする件数
IN_PROGRESS_COUNT = 3


def _dummy_photo(background: tuple[int, int, int], canopy: tuple[int, int, int] = (58, 110, 62)):
    """プレビュー用のダミー写真（単色 + 樹形のような図形）を生成する。"""
    from io import BytesIO

    from django.core.files.base import ContentFile
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (960, 960), background)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 780, 960, 960), fill=(196, 180, 160))  # 鉢
    draw.rectangle((440, 420, 520, 800), fill=(92, 68, 48))  # 幹
    for cx, cy, r in [(480, 360, 210), (330, 470, 130), (640, 470, 140)]:
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=canopy)
    buf = BytesIO()
    image.save(buf, format="JPEG", quality=85)
    return ContentFile(buf.getvalue(), name="demo.jpg")


def _months_ago(month_start: date, count: int) -> date:
    """``month_start`` の ``count`` か月前の 1 日を返す。"""
    index = month_start.year * 12 + (month_start.month - 1) - count
    return date(index // 12, index % 12 + 1, 1)


def seed_demo_data():
    """デモユーザーにデータを入れ、``(user, 盆栽のリスト, 品種のリスト)`` を返す。"""
    from django.contrib.auth import get_user_model
    from django.utils import timezone

    from apps.articles.models import ArticleSpeciesRelation, ArticleStatus, HelpArticle
    from apps.bonsai.models import BonsaiMedia, BonsaiPlant, BonsaiSpecies, Tag
    from apps.logs.models import (
        CareLog,
        CareLogExtraTask,
        Fertilizer,
        FertilizerForm,
        Pesticide,
        PesticideCategory,
        PesticideFormulation,
    )
    from apps.schedules.models import CareSchedule, CompletionSourceType, CompletionStatus
    from apps.schedules.services import compose_monthly_todos, mark_todo_done, set_todo_status

    User = get_user_model()
    user = User.objects.filter(email=DEMO_EMAIL).first()
    if user is None:
        user = User.objects.create_user(
            email=DEMO_EMAIL, password=DEMO_PASSWORD, display_name="デモ太郎"
        )

    species = {s.slug: s for s in BonsaiSpecies.objects.all()}
    today = timezone.localdate()
    now = timezone.now()
    month_start = date(today.year, today.month, 1)

    # --- タグ・盆栽 ---------------------------------------------------------
    tags = {
        name: Tag.objects.get_or_create(user=user, name=name, defaults={"color": color})[0]
        for name, color in TAG_COLORS.items()
    }
    plants: dict[str, Any] = {}
    for name, slug, health, acquired, notes, tag_names in PLANT_SPECS:
        if slug is not None and slug not in species:
            continue  # 品種マスタに無い品種の鉢は作らない
        plant, created = BonsaiPlant.objects.get_or_create(
            user=user,
            name=name,
            defaults={
                "species": species.get(slug) if slug else None,
                "health_status": health,
                "acquired_at": acquired,
                "notes": notes,
            },
        )
        if created:
            plant.tags.add(*(tags[tag] for tag in tag_names))
        plants[name] = plant

    # --- 肥料・薬剤マスタ（薬剤は商品名ではなく一般名の例にとどめる）---------
    fertilizers = {
        "標準固形肥料（共通）": Fertilizer.objects.get_or_create(
            user=None,
            name="標準固形肥料（共通）",
            defaults={
                "form_type": FertilizerForm.SOLID,
                "n": 5,
                "p": 5,
                "k": 5,
                "note": "共通マスタの例。",
            },
        )[0],
        "自家製油かす": Fertilizer.objects.get_or_create(
            user=user,
            name="自家製油かす",
            defaults={
                "form_type": FertilizerForm.SOLID,
                "n": 6,
                "p": 3,
                "k": 1,
                "is_organic": True,
                "note": "春と秋に置き肥。",
            },
        )[0],
        "液肥（薄め）": Fertilizer.objects.get_or_create(
            user=user,
            name="液肥（薄め）",
            defaults={
                "form_type": FertilizerForm.LIQUID,
                "n": 6,
                "p": 10,
                "k": 5,
                "note": "花もの・実ものに 2000 倍で。",
            },
        )[0],
    }
    pesticides = {
        name: Pesticide.objects.get_or_create(
            user=user,
            name=name,
            defaults={
                "category": category,
                "formulation": formulation,
                "default_dilution": dilution,
            },
        )[0]
        for name, category, formulation, dilution in [
            (
                "殺虫剤（乳剤）の例",
                PesticideCategory.INSECTICIDE,
                PesticideFormulation.EMULSION,
                "1000倍",
            ),
            (
                "殺菌剤（水和剤）の例",
                PesticideCategory.FUNGICIDE,
                PesticideFormulation.WETTABLE_POWDER,
                "1000倍",
            ),
            ("石灰硫黄合剤", PesticideCategory.DORMANT, PesticideFormulation.LIQUID, "20〜40倍"),
        ]
    }

    # --- 写真（まだ 1 枚も無い鉢にだけ入れる）-------------------------------
    without_media = {
        name
        for name, plant in plants.items()
        if not BonsaiMedia.objects.filter(bonsai=plant).exists()
    }
    for name, days_ago, caption, background, canopy in PHOTO_SPECS:
        if name not in without_media:
            continue
        plant = plants[name]
        # days_ago の大きい順に並べてあるので、最後（最新）の写真がカバーになる
        plant.cover_media = BonsaiMedia.objects.create(
            bonsai=plant,
            image_original=_dummy_photo(background, canopy),
            taken_at=today - timedelta(days=days_ago),
            caption=caption,
        )
        plant.save(update_fields=["cover_media"])

    # --- スケジュール（次回予定が今月に来るもの）-----------------------------
    schedules: dict[str, Any] = {}
    for plant_name, task_type, title, repeat_type, rule, day, notes in SCHEDULE_SPECS:
        if plant_name not in plants:
            continue
        next_run = today if day == 0 else month_start.replace(day=day)
        schedules[title], _created = CareSchedule.objects.get_or_create(
            user=user,
            title=title,
            defaults={
                "bonsai": plants[plant_name],
                "task_type": task_type,
                "repeat_type": repeat_type,
                "repeat_rule": rule,
                "start_date": today - timedelta(days=60),
                "next_run_at": next_run,
                "is_active": True,
                "notes": notes,
            },
        )

    # --- 作業ログ（同じ鉢・作業・メモのログがあれば作らない）-----------------
    logs_by_note: dict[str, Any] = {}
    for plant_name, task_type, days_ago, weather, temp, notes, evaluation, extra in LOG_SPECS:
        if plant_name not in plants:
            continue
        log, created = CareLog.objects.get_or_create(
            bonsai=plants[plant_name],
            user=user,
            task_type=task_type,
            notes=notes,
            defaults={
                "weather": weather,
                "temperature_c": temp,
                "health_evaluation": evaluation,
                "performed_at": now - timedelta(days=days_ago),
                "fertilizer": fertilizers.get(extra.get("fertilizer", "")),
                "fertilizer_amount": extra.get("amount", ""),
                "pest_control_purposes": extra.get("purposes", []),
                "pesticide_dilution": extra.get("dilution", ""),
                "spreader_used": extra.get("spreader", False),
                "pest_target": extra.get("target", ""),
            },
        )
        logs_by_note[notes] = log
        if created:
            log.pesticides.set([pesticides[name] for name in extra.get("pesticides", [])])
            for extra_type in extra.get("extra", []):
                CareLogExtraTask.objects.get_or_create(log=log, task_type=extra_type)

    # --- ToDo の完了実績 ----------------------------------------------------
    # 今月: 水やりスケジュールはログ付きで完了、残りは一部だけ完了にする
    if "黒松の水やり" in schedules:
        mark_todo_done(
            user,
            CompletionSourceType.SCHEDULE,
            f"schedule:{schedules['黒松の水やり'].id}",
            month_start,
            bonsai=plants.get("黒松 太郎"),
            log=logs_by_note.get("たっぷり灌水。"),
        )

    def complete_some(year_month: date, rate: int, offset: int = 0) -> None:
        """その月の ToDo を、おおよそ 10 件中 ``rate`` 件の割合で完了にする。

        件数の少ない月でも未完了が混ざるよう、並び順に対して飛び飛びに選ぶ。
        """
        todos = sorted(
            compose_monthly_todos(user, year_month), key=lambda t: (t.source_ref, t.title)
        )
        for index, todo in enumerate(todos):
            if todo.is_done or (index * 3 + offset) % 10 >= rate:
                continue
            mark_todo_done(user, todo.source_type, todo.source_ref, year_month)

    complete_some(month_start, CURRENT_COMPLETION_RATE)
    # 今月の未対応のうち何件かは「処理中」にしておく（3 種類のステータスの確認用）
    # 未完了のものから飛び飛びに選ぶ（再実行しても同じものを選ぶので増えない）
    not_done = [
        todo
        for todo in sorted(compose_monthly_todos(user, month_start), key=lambda t: t.source_ref)
        if not todo.is_done
    ]
    for todo in not_done[::3][:IN_PROGRESS_COUNT]:
        if todo.completion is None:
            set_todo_status(
                user, todo.source_type, todo.source_ref, month_start, CompletionStatus.IN_PROGRESS
            )
    for months_back, rate in PAST_COMPLETION_RATES.items():
        complete_some(_months_ago(month_start, months_back), rate, offset=months_back)

    # --- お役立ち記事（公開）------------------------------------------------
    for slug, title, summary, body, species_slug, category, featured in ARTICLE_SPECS:
        article, created = HelpArticle.objects.get_or_create(
            slug=slug,
            defaults={
                "title": title,
                "summary": summary,
                "body": body,
                "category": category,
                "is_featured": featured,
                "status": ArticleStatus.PUBLISHED,
                "author": user,
                "published_at": now - timedelta(days=5),
            },
        )
        related = species.get(species_slug) if species_slug else None
        if created and related:
            ArticleSpeciesRelation.objects.create(article=article, species=related, relevance=10)

    ordered_plants = [plants[name] for name, *_rest in PLANT_SPECS if name in plants]
    return user, ordered_plants, list(species.values())
