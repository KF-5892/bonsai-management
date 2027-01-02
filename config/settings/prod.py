"""Production settings."""

import sentry_sdk
from botocore.config import Config
from django.core.exceptions import ImproperlyConfigured
from sentry_sdk.integrations.django import DjangoIntegration

from .base import *  # noqa: F403
from .base import env

DEBUG = False
# 独自ドメインを使うときだけ設定する（CSRF_TRUSTED_ORIGINS はスキーム付きで列挙）
# 例: DJANGO_ALLOWED_HOSTS=bonsai.example.com / CSRF_TRUSTED_ORIGINS=https://bonsai.example.com
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# 〜.onrender.com のホスト名はサービスを作るまで確定しないので、Render が渡す値を自動で使う
RENDER_EXTERNAL_HOSTNAME = env("RENDER_EXTERNAL_HOSTNAME", default="")
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_EXTERNAL_HOSTNAME}")
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS に公開するホスト名を設定してください")

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
# PaaS 内部からの死活監視は http で来るため、ヘルスチェックだけはリダイレクトしない
SECURE_REDIRECT_EXEMPT = [r"^healthz/$"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

# DB への接続を使い回す。画面を開くたびに Supabase へつなぎ直すと、その分だけ表示が遅れる。
# 切れた接続は使う前に確かめて作り直す。同時に持つのは gunicorn のスレッド数（4）まで
DATABASES["default"]["CONN_MAX_AGE"] = 300  # noqa: F405
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True  # noqa: F405

# Supabase Storage（S3互換）経由のメディア配信。
# 静的ファイルの保存先（staticfiles）は base.py の WhiteNoise のまま変えない。
# Docker ビルド時の collectstatic は USE_S3_STORAGE=False で走るため、ここで staticfiles まで
# 切り替えるとビルド時と実行時でストレージが食い違い、マニフェスト不在で全ページが 500 になる。
if env("USE_S3_STORAGE", default=True, cast=bool):
    AWS_ACCESS_KEY_ID = env("AWS_ACCESS_KEY_ID")
    AWS_SECRET_ACCESS_KEY = env("AWS_SECRET_ACCESS_KEY")
    AWS_STORAGE_BUCKET_NAME = env("AWS_STORAGE_BUCKET_NAME")
    AWS_S3_ENDPOINT_URL = env("AWS_S3_ENDPOINT_URL")
    # Supabase プロジェクトのリージョンと一致させる（違うと署名エラーになる）
    AWS_S3_REGION_NAME = env("AWS_S3_REGION_NAME")
    AWS_S3_FILE_OVERWRITE = False
    AWS_DEFAULT_ACL = None
    CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
        # 署名付き URL の使い回し用（apps/common/storage.py）。プロセス内に置く
        "photo_urls": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "photo_urls",
            "OPTIONS": {"MAX_ENTRIES": 2000},
        },
    }
    STORAGES["default"] = {  # noqa: F405
        "BACKEND": "apps.common.storage.CachedUrlS3Storage",
        "OPTIONS": {
            # 写真をブラウザに保存させる。Supabase の既定は no-cache で、表示のたびに読み直しになる。
            # 他人と共有されるキャッシュには残さない（private）
            "object_parameters": {"CacheControl": "private, max-age=3600"},
            # boto3 の既定値は AWS 本家向けで、Supabase では写真を表示できない。
            # - 署名付き URL: 既定は旧方式（SigV2）になるが、Supabase は SigV4 しか受け付けない
            # - URL の形: バケット名をホスト名でなくパスに置く
            # - チェックサム: 必須の操作だけに付ける（S3 互換サービスは既定の形式を拒むことがある）
            "client_config": Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        },
    }

# メールサービス（SMTP）が未設定の間は、送る代わりに本文を標準出力（Render Logs）へ出す。
# SMTP のまま接続に失敗すると、確認メールを送る新規登録まで 500 になるため。
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_BACKEND = (
    "django.core.mail.backends.smtp.EmailBackend"
    if EMAIL_HOST
    else "django.core.mail.backends.console.EmailBackend"
)
PASSWORD_RESET_ENABLED = bool(EMAIL_HOST)
EMAIL_TIMEOUT = 10  # ポートが塞がれている環境で、画面が固まったままにならないようにする
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
# Render の無料プランは 25 / 465 / 587 番への送信を塞いでいるため、2525 番を既定にする
EMAIL_PORT = env.int("EMAIL_PORT", default=2525)
EMAIL_USE_TLS = True
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="noreply@example.com")

sentry_dsn = env("SENTRY_DSN", default="")
if sentry_dsn:
    sentry_sdk.init(
        dsn=sentry_dsn,
        integrations=[DjangoIntegration()],
        traces_sample_rate=0.1,
        send_default_pii=False,
        environment=env("DJANGO_ENV", default="production"),
    )

# ログは標準出力へ（Render などの PaaS はコンテナの stdout を収集する）
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "default": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "default"},
    },
    "root": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", default="INFO")},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}
