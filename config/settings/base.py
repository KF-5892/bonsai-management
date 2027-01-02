"""Base settings shared across environments."""

from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env(
    DJANGO_DEBUG=(bool, False),
    USE_S3_STORAGE=(bool, False),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY", default="insecure-dev-key-change-me")
DEBUG = env("DJANGO_DEBUG")
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    # third-party
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    # local
    "apps.accounts",
    "apps.bonsai",
    "apps.schedules",
    "apps.logs",
    "apps.articles",
    "apps.assistant",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.accounts.context_processors.theme",
                "apps.accounts.context_processors.password_reset",
                "apps.assistant.context_processors.assistant",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default="postgres://bonsai:bonsai@localhost:5432/bonsai",
    ),
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "ja"
TIME_ZONE = "Asia/Tokyo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
# Django 5.1 では STATICFILES_STORAGE / DEFAULT_FILE_STORAGE は無視される（STORAGES に統一）。
# 静的ファイルは WhiteNoise が配信（DEBUG=True の間はハッシュ無し・マニフェスト不要で動く）。
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"

SITE_ID = 1

# django-allauth
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
# カスタム User は username を廃止し email をログイン ID とする。
# allauth のデフォルト（"username"）のままだと signup フォームが
# 存在しない username フィールドを参照して落ちるため明示的に無効化する。
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_USER_MODEL_EMAIL_FIELD = "email"
ACCOUNT_EMAIL_VERIFICATION = "optional"
ACCOUNT_UNIQUE_EMAIL = True
# ユーザー ID が UUID なので、そのままでは再設定のリンクが必ず無効になる。両方で対応する
ACCOUNT_ADAPTER = "apps.accounts.adapter.AccountAdapter"
ACCOUNT_FORMS = {"user_token": "apps.accounts.forms.PasswordResetTokenForm"}
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/accounts/login/"
# 再設定のメールを送れるか。False の間は、画面に再設定の入口を出さず管理者への連絡を案内する
PASSWORD_RESET_ENABLED = True

SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"access_type": "online"},
    },
}
# 両方そろったときだけ登録する。登録しなければ、ログイン画面に Google のボタンは出ない
_google_client_id = env("GOOGLE_OAUTH_CLIENT_ID", default="")
_google_client_secret = env("GOOGLE_OAUTH_CLIENT_SECRET", default="")
if _google_client_id and _google_client_secret:
    SOCIALACCOUNT_PROVIDERS["google"]["APP"] = {
        "client_id": _google_client_id,
        "secret": _google_client_secret,
        "key": "",
    }

# 画像アップロード上限（10MB）
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

# アプリ固有定数
BONSAI_IMAGE_MAX_LONG_EDGE = 2048
BONSAI_IMAGE_VARIANTS = {
    "medium": 1080,
    "thumbnail": 320,
}

# AI 相談（Cloudflare Workers AI）。アカウント ID とトークンの両方があるときだけ画面に出る
_cloudflare_account_id = env("CLOUDFLARE_ACCOUNT_ID", default="")
AI_CHAT_BASE_URL = env(
    "AI_CHAT_BASE_URL",
    default=(
        f"https://api.cloudflare.com/client/v4/accounts/{_cloudflare_account_id}/ai/v1"
        if _cloudflare_account_id
        else ""
    ),
)
AI_CHAT_API_TOKEN = env("CLOUDFLARE_AI_TOKEN", default="")
AI_CHAT_MODEL = env("AI_CHAT_MODEL", default="@cf/zai-org/glm-4.7-flash")
# 答える前に考えさせる。切ると速いが、調べずに答えたり、記録の依頼を取り違えたりしやすい
AI_CHAT_THINKING = env.bool("AI_CHAT_THINKING", default=True)
# 1 人が 1 日に質問できる回数と、アプリ全体で 1 日に使う量（Cloudflare の無料枠は 10,000）
AI_CHAT_DAILY_QUESTIONS = env.int("AI_CHAT_DAILY_QUESTIONS", default=30)
AI_CHAT_DAILY_NEURONS = env.int("AI_CHAT_DAILY_NEURONS", default=9_000)
