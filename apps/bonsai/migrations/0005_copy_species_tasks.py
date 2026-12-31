"""品種の作業と見ごろを、JSON の列から 1 件 1 行の表へ写す。

元の列は消さない。読み取れない要素（月が不正など）は、これまでも画面に出ていなかったため
写さない。
"""

from django.db import migrations

from apps.bonsai.species_ids import species_task_id, viewing_season_id

PERIODS = {"上旬": 1, "中旬": 2, "下旬": 3}


def _month(value):
    try:
        month = int(str(value))
    except ValueError:
        return None
    return month if 1 <= month <= 12 else None


def _period(value):
    """旬を番号にする。作業の旬は「4月上旬」のような書き方でも表示されていた。"""
    return next((n for label, n in PERIODS.items() if label in str(value or "")), None)


def _entries(value):
    """(元の番号, 要素) を返す。番号は完了の記録と対応するため、詰めない。"""
    if isinstance(value, list):
        for index, entry in enumerate(value):
            if isinstance(entry, dict):
                yield index, entry


def copy_species_tasks(apps, schema_editor):
    SpeciesTask = apps.get_model("bonsai", "SpeciesTask")
    SpeciesViewingSeason = apps.get_model("bonsai", "SpeciesViewingSeason")
    tasks, seasons = [], []
    for species in apps.get_model("bonsai", "BonsaiSpecies").objects.all():
        for index, entry in _entries(species.monthly_tasks):
            month = _month(entry.get("month"))
            if month is None:
                continue
            tasks.append(
                SpeciesTask(
                    id=species_task_id(species.id, index),
                    species_id=species.id,
                    month=month,
                    period=_period(entry.get("period")),
                    task_type=str(entry.get("task_type") or "other")[:32],
                    description=str(entry.get("description") or ""),
                )
            )
        for index, entry in _entries(species.viewing_seasons):
            start_month, end_month = _month(entry.get("start_month")), _month(entry.get("end_month"))
            start_period = PERIODS.get(str(entry.get("start_period")))
            end_period = PERIODS.get(str(entry.get("end_period")))
            if None in (start_month, end_month, start_period, end_period):
                continue
            seasons.append(
                SpeciesViewingSeason(
                    id=viewing_season_id(species.id, index),
                    species_id=species.id,
                    kind=str(entry.get("kind") or "")[:16],
                    start_month=start_month,
                    start_period=start_period,
                    end_month=end_month,
                    end_period=end_period,
                    shift=str(entry.get("shift") or "")[:16],
                    description=str(entry.get("description") or ""),
                )
            )
    SpeciesTask.objects.bulk_create(tasks, ignore_conflicts=True)
    SpeciesViewingSeason.objects.bulk_create(seasons, ignore_conflicts=True)


class Migration(migrations.Migration):

    dependencies = [
        ("bonsai", "0004_species_tasks_and_viewings"),
    ]

    operations = [
        # 元の列が残っているので、戻すときは表を消すだけでよい
        migrations.RunPython(copy_species_tasks, migrations.RunPython.noop),
    ]
