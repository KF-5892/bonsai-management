"""本番の gunicorn 設定。

アプリの読み込み（preload_app）と DB の準備（bootstrap）を 1 つのプロセスで行う。
``manage.py bootstrap`` を別に走らせるとアプリを 2 回読み込むことになり、
CPU の少ない無料プランではスリープからの復帰が 10 秒ほど遅くなる。
"""

import os

wsgi_app = "config.wsgi:application"
bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"  # PORT は Render 等の PaaS が注入する
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
threads = 4
preload_app = True
timeout = 60
accesslog = "-"
errorlog = "-"


def on_starting(server):
    """アプリの読み込み後、ポートを開く前に 1 度だけ呼ばれる。

    ここで例外が出ると gunicorn は起動せずに終わるので、準備に失敗したまま公開されない。
    """
    from django.core.management import call_command
    from django.db import connections

    call_command("bootstrap")
    # 開いた接続を、このあと fork するワーカーと共有しない
    connections.close_all()
