"""行を消したとき・画像を差し替えたときに、保存先（Supabase Storage）の画像ファイルも消す。

Django は行を消してもファイルを残すため、何もしないと保存先の容量が減らない。
"""

from __future__ import annotations

import logging
from functools import partial
from typing import Any

from django.core.files.storage import Storage
from django.db import models, transaction
from django.db.models.signals import post_delete, post_save, pre_save

logger = logging.getLogger(__name__)

_OLD_FILES = "_old_file_names"


def delete_files_with_rows(model: type[models.Model]) -> None:
    """``model`` の行が消えたとき・画像が変わったときに、使われなくなったファイルを消す。"""
    post_delete.connect(_after_delete, sender=model, dispatch_uid=f"files-delete-{model.__name__}")
    pre_save.connect(_before_save, sender=model, dispatch_uid=f"files-pre-{model.__name__}")
    post_save.connect(_after_save, sender=model, dispatch_uid=f"files-post-{model.__name__}")


def _file_fields(model: type[models.Model]) -> list[models.FileField]:
    return [field for field in model._meta.concrete_fields if isinstance(field, models.FileField)]


def _names(instance: models.Model) -> dict[str, str]:
    return {
        field.attname: getattr(instance, field.attname).name or ""
        for field in _file_fields(type(instance))
    }


def _after_delete(sender: type[models.Model], instance: models.Model, **kwargs: Any) -> None:
    _discard(sender, _names(instance))


def _before_save(
    sender: type[models.Model],
    instance: models.Model,
    raw: bool = False,
    update_fields: Any = None,
    **kwargs: Any,
) -> None:
    """保存の前に、いま DB にあるファイル名を控える。"""
    attnames = [field.attname for field in _file_fields(sender)]
    if update_fields is not None:
        attnames = [name for name in attnames if name in update_fields]
    old: dict[str, str] = {}
    if not raw and not instance._state.adding and attnames:
        old = sender._default_manager.filter(pk=instance.pk).values(*attnames).first() or {}
    setattr(instance, _OLD_FILES, old)


def _after_save(sender: type[models.Model], instance: models.Model, **kwargs: Any) -> None:
    old = instance.__dict__.pop(_OLD_FILES, {})
    new = _names(instance)
    _discard(sender, {attname: name for attname, name in old.items() if name != new[attname]})


def _discard(sender: type[models.Model], names: dict[str, str]) -> None:
    """トランザクションが確定してから消す。取り消された削除でファイルを失わない。"""
    for field in _file_fields(sender):
        name = names.get(field.attname)
        if name:
            transaction.on_commit(
                partial(_delete_unused, sender, field.attname, field.storage, name)
            )


def _delete_unused(sender: type[models.Model], attname: str, storage: Storage, name: str) -> None:
    try:
        # 同じファイルを指す行が残っていれば消さない
        if sender._default_manager.filter(**{attname: name}).exists():
            return
        storage.delete(name)
    except Exception:
        # 消せなくても操作は成功させる。ファイルが残るだけで、画面には影響しない
        logger.exception("画像ファイルを消せませんでした: %s", name)
