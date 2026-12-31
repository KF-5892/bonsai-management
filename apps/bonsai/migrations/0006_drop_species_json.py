"""表へ移し終えた、品種の JSON の列（月別作業・見ごろ）を消す。

内容は 0005 で ``SpeciesTask`` / ``SpeciesViewingSeason`` に写してある。戻すと空の列ができるだけで、
消した JSON は復元しない。
"""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("bonsai", "0005_copy_species_tasks"),
        # 完了の結び直し。戻すときに JSON の列を読むため、先に済ませておく
        ("schedules", "0004_completion_by_task_id"),
    ]

    operations = [
        migrations.RemoveField(model_name="bonsaispecies", name="monthly_tasks"),
        migrations.RemoveField(model_name="bonsaispecies", name="viewing_seasons"),
    ]
