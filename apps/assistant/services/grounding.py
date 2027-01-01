"""AI が書いた文章から、アプリの情報に無い助言を取り除く。

育て方の答えは原文で出す（passages.py）ため、AI が書くのは記録・予定の説明や聞き返しだけの
はずだが、そこにも助言を書き足すことがある。言葉の重なりで見分けるので、指示の補助と考える。
"""

from __future__ import annotations

import re
import unicodedata

NOT_FOUND = "アプリの品種情報と記事には、この質問の答えが見つかりませんでした。"
CARE_NOT_FOUND = "育て方については、アプリの品種情報と記事に当てはまる説明が見つかりませんでした。"
REMOVED_NOTE = "アプリの情報で確かめられなかった説明は省きました。"
MIN_OVERLAP = 0.5  # 言い換えた文でも、資料にあれば半分以上は重なる

# 助言の言い回し
_ADVICE = re.compile(
    r"ましょう|ください|(すす|勧)め|目安|適期|と(いい|よい|良い)|必要|大切|避け|いけ(ない|ません)"
    r"|効果|原因|防(げ|ぎ|ぐ)|べき|一般(的)?に"
)
# 言い切りでも、育て方の説明かもしれない言葉
_CARE = re.compile(
    r"水やり|潅水|葉水|植え替え|剪定|施肥|肥料|消毒|観察|芽摘み|葉刈り|針金|挿し木|接ぎ木"
    r"|病|虫|薬|土|日陰|日当たり|置き場|休眠|冬越し|夏越し|根|枝|葉|芽|花|実|樹"
)
# 利用者の記録の説明（済んだ作業や、日まで分かる日付）
_RECORD = re.compile(
    r"(した|ました|でした)(?!ら|り|場合|後|あと|とき)|済ませ|済み|とのこと|\d月\d+日|\d{4}-\d\d-\d\d"
)
# 見出し、聞き返し、断り、アプリの操作、製品表示や店で確かめる案内
_HARMLESS = re.compile(
    r"[?？]|教えてください|お(知らせ|聞かせ)ください|記録する|画面|相談|手伝"
    r"|ラベル|製品の表示|園芸店|盆栽園"
    r"|(あり|書かれてい|載ってい|見つかり|調べられ|でき|分かり)ません"
    r"|(記録|予定|やること|情報).{0,4}(なし|ない|無い|無し)"
    r"|[:：]\s*$"
)


def drop_unsourced(text: str, known: str, *, every_sentence: bool = False) -> str:
    """育て方に触れた文のうち、言葉が ``known`` と重ならないものを取り除く。

    ``every_sentence`` は、記録と予定の説明しか無いはずの文章に使う。そこに混ざった説明は、
    手入れの言葉が無くても確かめ、消したことも断らない（続けて原文を出すため）。
    """
    source = _pairs(known)

    def is_kept(part: str) -> bool:
        if not part.strip() or _HARMLESS.search(part):
            return True
        if not _ADVICE.search(part):
            if _RECORD.search(part):
                return True
            if not (every_sentence or _CARE.search(part)):
                return True
        return _overlap(part, source) >= MIN_OVERLAP

    parts = re.split(r"(?<=[。\n])", text)
    kept = [part for part in parts if is_kept(part)]
    if len(kept) == len(parts):
        return text
    result = "".join(kept).strip()
    if every_sentence:
        return result
    return f"{result}\n\n{REMOVED_NOTE}" if result else NOT_FOUND


def _pairs(text: str) -> set[str]:
    text = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text))
    return {text[i : i + 2] for i in range(len(text) - 1)}


def _overlap(part: str, source: set[str]) -> float:
    # 「しましょう」などの文末は資料と違って当たり前なので、比べる前に外す
    pairs = _pairs(re.sub(r"(し|き|り|え|み)?(ましょう|てください|です|ます)", "", part))
    return len(pairs & source) / len(pairs) if pairs else 1.0
