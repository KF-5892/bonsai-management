"""本番設定（config.settings.prod）のテスト。

テストは開発設定で動くため、本番設定は別プロセスで読み込んで確かめる。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any

from django.conf import settings

PROD_ENV = {
    "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    "DJANGO_SECRET_KEY": "test-only-not-a-secret",
    "DJANGO_DEBUG": "False",
    "DATABASE_URL": "sqlite://:memory:",
    "RENDER_EXTERNAL_HOSTNAME": "bonsai-test.onrender.com",
    "AWS_ACCESS_KEY_ID": "dummy",
    "AWS_SECRET_ACCESS_KEY": "dummy",
    "AWS_STORAGE_BUCKET_NAME": "bonsai-media",
    "AWS_S3_ENDPOINT_URL": "https://ref.supabase.co/storage/v1/s3",
    "AWS_S3_REGION_NAME": "ap-southeast-1",
    # 開発機の .env より優先させる
    "DJANGO_ALLOWED_HOSTS": "",
    "CSRF_TRUSTED_ORIGINS": "",
    "USE_S3_STORAGE": "True",
    "SENTRY_DSN": "",
    "EMAIL_HOST": "",
    "GOOGLE_OAUTH_CLIENT_ID": "",
    "GOOGLE_OAUTH_CLIENT_SECRET": "",
}


def run_prod(code: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-W", "ignore", "-c", "import django, json; django.setup()\n" + code],
        env={**os.environ, **PROD_ENV, **env},
        cwd=settings.BASE_DIR,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def prod_values(code: str, **env: str) -> Any:
    res = run_prod(code, **env)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout.splitlines()[-1])


READ_SETTINGS = """
from django.conf import settings as s
print(json.dumps([s.ALLOWED_HOSTS, s.CSRF_TRUSTED_ORIGINS, s.EMAIL_BACKEND]))
"""


def test_render_hostname_is_accepted_automatically():
    hosts, origins, backend = prod_values(READ_SETTINGS)
    assert hosts == ["bonsai-test.onrender.com"]
    assert origins == ["https://bonsai-test.onrender.com"]
    assert backend.endswith("console.EmailBackend")  # SMTP 未設定でも登録が 500 にならない


def test_custom_domain_and_smtp():
    hosts, _, backend = prod_values(
        READ_SETTINGS, DJANGO_ALLOWED_HOSTS="bonsai.example.com", EMAIL_HOST="smtp.example.com"
    )
    assert hosts == ["bonsai.example.com", "bonsai-test.onrender.com"]
    assert backend.endswith("smtp.EmailBackend")


def test_password_reset_is_offered_only_when_mail_can_be_sent():
    code = "from django.conf import settings as s\nprint(json.dumps(s.PASSWORD_RESET_ENABLED))"
    assert prod_values(code) is False
    assert prod_values(code, EMAIL_HOST="smtp.example.com") is True


def test_google_login_needs_both_values():
    code = """
from django.conf import settings as s
print(json.dumps(s.SOCIALACCOUNT_PROVIDERS["google"].get("APP")))
"""
    assert prod_values(code) is None
    assert prod_values(code, GOOGLE_OAUTH_CLIENT_ID="id") is None
    assert prod_values(code, GOOGLE_OAUTH_CLIENT_SECRET="secret") is None
    app = prod_values(code, GOOGLE_OAUTH_CLIENT_ID="id", GOOGLE_OAUTH_CLIENT_SECRET="secret")
    assert app == {"client_id": "id", "secret": "secret", "key": ""}


def test_refuses_to_start_without_any_host():
    res = run_prod(READ_SETTINGS, RENDER_EXTERNAL_HOSTNAME="")
    assert res.returncode != 0
    assert "DJANGO_ALLOWED_HOSTS" in res.stderr


def test_photo_storage_requests_are_accepted_by_supabase():
    """署名は SigV4、バケット名はパス、アップロードは特殊な分割形式を使わない。"""
    url, uploads = prod_values(
        """
from botocore.awsrequest import AWSResponse
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

uploads = []

def fake_send(request, **kwargs):
    # 通信せずに、送ろうとした内容だけ記録する
    if request.method == "PUT":
        uploads.append([request.url, {k.lower(): str(v) for k, v in request.headers.items()}])
    raw = type("Raw", (), {"stream": lambda self, **kw: iter([b""]), "read": lambda self, *a: b""})()
    return AWSResponse(request.url, 200 if request.method == "PUT" else 404, {}, raw)

default_storage.connection.meta.client.meta.events.register("before-send.s3", fake_send)
default_storage.save("a/b.jpg", ContentFile(b"photo"))
print(json.dumps([default_storage.url("a/b.jpg"), uploads]))
"""
    )
    assert url.startswith("https://ref.supabase.co/storage/v1/s3/bonsai-media/a/b.jpg?")
    assert "X-Amz-Algorithm=AWS4-HMAC-SHA256" in url
    assert "ap-southeast-1" in url

    [(upload_url, headers)] = uploads
    assert upload_url == "https://ref.supabase.co/storage/v1/s3/bonsai-media/a/b.jpg"
    assert "aws-chunked" not in headers.get("content-encoding", "")
    assert "x-amz-trailer" not in headers
    assert "private, max-age=3600" in headers["cache-control"]


def test_photo_url_is_reused_until_the_photo_is_deleted():
    """URL が毎回変わるとブラウザのキャッシュが効かない。削除後は同じ名前でも別の URL にする。"""
    first, second, other, after_delete = prod_values(
        """
import datetime
from unittest import mock
from botocore.awsrequest import AWSResponse
from django.core.files.storage import default_storage

raw = type("Raw", (), {"stream": lambda self, **kw: iter([b""]), "read": lambda self, *a: b""})()
default_storage.connection.meta.client.meta.events.register(
    "before-send.s3", lambda request, **kw: AWSResponse(request.url, 204, {}, raw)
)

def url_at(name, minute):
    now = datetime.datetime(2026, 1, 1, 0, minute)
    with mock.patch("botocore.auth.get_current_datetime", return_value=now):
        return default_storage.url(name)

urls = [url_at("a.jpg", 0), url_at("a.jpg", 1), url_at("b.jpg", 1)]
default_storage.delete("a.jpg")
print(json.dumps([*urls, url_at("a.jpg", 2)]))
"""
    )
    assert first == second
    assert "/b.jpg?" in other
    assert after_delete != first


def test_photo_names_are_accepted_by_supabase():
    """日本語や全角文字の名前は Supabase に拒否され、アップロードが 500 になる。"""
    names = prod_values(
        """
from django.core.files.storage import default_storage
names = ["IMG_9296２.jpg", "盆栽.JPG", "黒松 春 2026.png", "IMG_9296 (1).jpg", "盆栽_original.jpg"]
print(json.dumps([default_storage.generate_filename("bonsai/2026/12/" + n) for n in names]))
"""
    )
    assert names == [
        "bonsai/2026/12/IMG_92962.jpg",
        "bonsai/2026/12/photo.JPG",
        "bonsai/2026/12/2026.png",
        "bonsai/2026/12/IMG_9296_1.jpg",
        "bonsai/2026/12/original.jpg",
    ]


def test_photo_urls_share_one_connection_between_threads():
    """接続の準備は遅いので、スレッドごとに作り直さない。"""
    values = prod_values(
        """
import threading
from django.core.files.storage import default_storage
seen = []
def work():
    default_storage.url("photo.jpg")
    seen.append(id(default_storage.connection))
threads = [threading.Thread(target=work) for _ in range(4)]
[t.start() for t in threads]
[t.join() for t in threads]
print(json.dumps([len(seen), len(set(seen))]))
"""
    )
    assert values == [4, 1]


def test_startup_prepares_photo_connection_without_database_access():
    """起動時に済ませる準備。DB への接続はワーカーに引き継げないので開かない。"""
    values = prod_values(
        """
import config.wsgi
from django.core.files.storage import default_storage
from django.db import connection
print(json.dumps([default_storage._shared_connection is not None, connection.connection is None]))
"""
    )
    assert values == [True, True]
