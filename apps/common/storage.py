"""写真の保存先（Supabase Storage）。"""

from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from typing import Any

from django.core.cache import caches
from storages.backends.s3 import S3Storage

# 署名付き URL の有効期限（既定 1 時間）より短くし、画面を開いた直後に期限が切れないようにする
URL_REUSE_SECONDS = 30 * 60


class CachedUrlS3Storage(S3Storage):
    """署名付き URL をしばらく使い回す S3 ストレージ。

    署名は作るたびに変わるため、そのままでは画面を開くたびに別の URL になり、
    ブラウザが保存済みの写真を使えない。
    """

    def get_valid_name(self, name: str) -> str:
        """保存名を半角英数字にそろえる。Supabase は日本語や全角文字を含む名前を 400 で拒否する。"""
        stem, ext = os.path.splitext(unicodedata.normalize("NFKC", name))
        stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_")
        ext = re.sub(r"[^A-Za-z0-9.]", "", ext)
        return f"{stem or 'photo'}{ext}"

    @staticmethod
    def _url_key(name: str) -> str:
        return hashlib.sha256(name.encode()).hexdigest()

    def url(
        self,
        name: str,
        parameters: dict[str, Any] | None = None,
        expire: int | None = None,
        http_method: str | None = None,
    ) -> str:
        if parameters or expire is not None or http_method:
            return super().url(name, parameters, expire, http_method)
        cache = caches["photo_urls"]
        key = self._url_key(name)
        url = cache.get(key)
        if url is None:
            url = super().url(name)
            cache.set(key, url, URL_REUSE_SECONDS)
        return url

    def delete(self, name: str) -> None:
        super().delete(name)
        # 同じ名前で別の写真が保存されたとき、ブラウザに残った古い写真を出さない
        caches["photo_urls"].delete(self._url_key(name))
