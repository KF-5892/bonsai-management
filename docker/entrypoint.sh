#!/usr/bin/env bash
# コンテナ起動時に DB の準備（マイグレーション・初期データ・管理者）を済ませてから
# gunicorn を起動する。単一インスタンス運用を前提にしている。複数インスタンスで
# 同時起動する構成にしたら、bootstrap はデプロイ前フック側へ移すこと。
set -euo pipefail

python manage.py bootstrap

# PORT は Render 等の PaaS が注入する。WEB_CONCURRENCY でワーカー数を調整できる。
# --preload: アプリの読み込みを 1 回で済ませ、CPU の少ない無料プランでも早く起動させる
exec gunicorn config.wsgi:application \
  --bind "0.0.0.0:${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-2}" \
  --threads 4 \
  --preload \
  --timeout 60 \
  --access-logfile - \
  --error-logfile -
