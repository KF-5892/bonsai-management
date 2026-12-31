"""品種の作業の完了を、作業の「番号」ではなく「ID」に結び付ける。

``species_task:{品種}:{月}:{番号}:{鉢}`` → ``species_task:{作業}:{鉢}``

対応する作業がもう無い完了は、これまでもどの「やること」にも出ていないため変えない。
"""

from django.db import migrations, models

from apps.bonsai.species_ids import species_task_id

PREFIX = "species_task:"


def _completions(apps):
    return apps.get_model("schedules", "CareScheduleCompletion").objects.filter(
        source_type="species_task", source_ref__startswith=PREFIX
    )


def link_by_task_id(apps, schema_editor):
    months = dict(apps.get_model("bonsai", "SpeciesTask").objects.values_list("id", "month"))
    for completion in _completions(apps):
        parts = completion.source_ref.removeprefix(PREFIX).split(":")
        if len(parts) != 4:
            continue
        species_id, month, index, plant_id = parts
        task_id = species_task_id(species_id, index)
        if str(months.get(task_id)) == month:
            completion.source_ref = f"{PREFIX}{task_id}:{plant_id}"
            completion.save(update_fields=["source_ref"])


def link_by_index(apps, schema_editor):
    legacy = {}
    for species in apps.get_model("bonsai", "BonsaiSpecies").objects.all():
        for index, entry in enumerate(species.monthly_tasks or []):
            if isinstance(entry, dict):
                legacy[species_task_id(species.id, index)] = (
                    f"{species.id}:{entry.get('month')}:{index}"
                )
    for completion in _completions(apps):
        parts = completion.source_ref.removeprefix(PREFIX).split(":")
        if len(parts) == 2 and parts[0] in legacy:
            completion.source_ref = f"{PREFIX}{legacy[parts[0]]}:{parts[1]}"
            completion.save(update_fields=["source_ref"])


class Migration(migrations.Migration):

    dependencies = [
        ("bonsai", "0005_copy_species_tasks"),
        ("schedules", "0003_todo_status_in_progress"),
    ]

    operations = [
        migrations.AlterField(
            model_name="careschedulecompletion",
            name="source_ref",
            field=models.CharField(
                help_text="例: species_task:{species_task_id}:{bonsai_id} / schedule:{schedule_id} / advice:{advice_id}",
                max_length=200,
                verbose_name="参照キー",
            ),
        ),
        migrations.RunPython(link_by_task_id, link_by_index),
    ]
