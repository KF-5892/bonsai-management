"""品種の作業・見ごろを JSON から表へ移したときの、行の ID の決め方。

移行した行と初期データの行は、ID を「品種 ID + 元の JSON での番号」から計算する。

- 番号で記録されていた完了（``species_task:{品種}:{月}:{番号}:{鉢}``）を、作業へ結び直せる
- 移行済みの DB に初期データをもう一度読み込んでも、行が二重にならない

管理画面で追加した行は、通常どおり UUIDv7 になる。
"""

from __future__ import annotations

import uuid

_NAMESPACE = uuid.UUID("6f0d9d2e-6f5b-4d0c-9a57-3b1f5f8f2c10")


def species_task_id(species_id: str, index: int | str) -> str:
    return str(uuid.uuid5(_NAMESPACE, f"task:{species_id}:{index}"))


def viewing_season_id(species_id: str, index: int | str) -> str:
    return str(uuid.uuid5(_NAMESPACE, f"viewing:{species_id}:{index}"))
