"""共通フォームユーティリティ。

Tailwind CSS のクラスをまとめて適用するための ``TailwindFormMixin`` を提供する。
ModelForm に多重継承させると、初期化時に各フィールドの widget へ統一的な
CSS クラスを付与する。
"""

from __future__ import annotations

from typing import Any

from django import forms

# 見た目の定義は static/css/src/input.css（.text-field / .checkbox）にまとめてある
INPUT_CLASS = "text-field"
TEXTAREA_CLASS = INPUT_CLASS
SELECT_CLASS = INPUT_CLASS
CHECKBOX_CLASS = "checkbox"
FILE_CLASS = (
    "block w-full text-body-medium text-on-surface-variant "
    "file:mr-4 file:h-10 file:cursor-pointer file:rounded-full file:border file:border-solid "
    "file:border-outline file:bg-transparent file:px-6 file:text-label-large file:text-primary"
)

# ブラウザの <input type="datetime-local"> が受け付ける唯一の書式。
# Django 既定の "%Y-%m-%d %H:%M:%S" を渡すと初期値が無視され空欄になる。
DATETIME_LOCAL_FORMAT = "%Y-%m-%dT%H:%M"


class DateTimeLocalInput(forms.DateTimeInput):
    """``datetime-local`` 入力。初期値を ISO 8601（T 区切り）で描画する。"""

    input_type = "datetime-local"

    def __init__(self, attrs: dict[str, Any] | None = None) -> None:
        super().__init__(attrs=attrs, format=DATETIME_LOCAL_FORMAT)


class TailwindFormMixin:
    """フォームの widget に Tailwind CSS クラスを自動付与するミックスイン。"""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[misc]
        for field in self.fields.values():  # type: ignore[attr-defined]
            widget = field.widget
            existing = widget.attrs.get("class", "")
            if isinstance(widget, forms.Textarea):
                klass = TEXTAREA_CLASS
            elif isinstance(widget, forms.CheckboxSelectMultiple | forms.RadioSelect):
                # 選択肢群は _partials/form_fields.html 側で 1 つずつ描画する。
                # ここで付けたクラスは各 <input> に渡る（ラッパー div には使わない）。
                klass = CHECKBOX_CLASS
            elif isinstance(widget, forms.Select | forms.SelectMultiple):
                klass = SELECT_CLASS
            elif isinstance(widget, forms.CheckboxInput):
                klass = CHECKBOX_CLASS
            elif isinstance(widget, forms.ClearableFileInput | forms.FileInput):
                klass = FILE_CLASS
            else:
                klass = INPUT_CLASS
            widget.attrs["class"] = (existing + " " + klass).strip()
