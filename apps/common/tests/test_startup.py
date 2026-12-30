"""本番の起動処理（docker/gunicorn.conf.py）のテスト。"""

from __future__ import annotations

import runpy

import pytest


@pytest.fixture
def load_config(settings, monkeypatch):
    def load(**env: str) -> dict:
        for name in ("PORT", "WEB_CONCURRENCY"):
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return runpy.run_path(str(settings.BASE_DIR / "docker" / "gunicorn.conf.py"))

    return load


def test_config_follows_the_platform(load_config):
    config = load_config(PORT="10000", WEB_CONCURRENCY="1")
    assert config["bind"] == "0.0.0.0:10000"
    assert config["workers"] == 1
    # 先に読み込まないと、bootstrap の時点で Django が初期化されていない
    assert config["preload_app"] is True


def test_database_is_prepared_and_connections_are_not_shared(load_config, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr("django.core.management.call_command", lambda name: calls.append(name))
    monkeypatch.setattr("django.db.connections.close_all", lambda: calls.append("close_all"))
    load_config()["on_starting"](None)
    assert calls == ["bootstrap", "close_all"]


def test_failed_preparation_stops_the_startup(load_config, monkeypatch):
    def fail(name: str) -> None:
        raise RuntimeError("migration failed")

    monkeypatch.setattr("django.core.management.call_command", fail)
    with pytest.raises(RuntimeError):
        load_config()["on_starting"](None)
