"""WSGI config."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")

application = get_wsgi_application()

from apps.common.warmup import warm_up  # noqa: E402  Django の初期化後に読み込む

warm_up()
