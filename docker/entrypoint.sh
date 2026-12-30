#!/usr/bin/env bash
# DB の準備（マイグレーション・初期データ・管理者）も gunicorn の起動処理の中で行う
# （docker/gunicorn.conf.py）。単一インスタンス運用を前提にしている。複数インスタンスで
# 同時起動する構成にしたら、bootstrap はデプロイ前フック側へ移すこと。
set -euo pipefail

exec gunicorn --config docker/gunicorn.conf.py
