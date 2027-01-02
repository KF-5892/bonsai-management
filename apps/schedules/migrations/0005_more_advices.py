"""稼働中の DB に、追加した月ごとの助言（各月 1 件）と、既存の文の修正を届ける。

管理画面で編集した助言は変えない。
"""

import json
from pathlib import Path

from django.db import migrations

# この時点の追加・修正の写し。以後の fixture の変更に影響されない
SEED = Path(__file__).resolve().with_name("0005_advices.json")


def add_advices(apps, schema_editor):
    advices = apps.get_model("schedules", "MonthlyAdvice").objects.using(
        schema_editor.connection.alias
    )
    if not advices.exists():
        return  # 新しい DB。このあと bootstrap / loaddata が全件を投入する
    seed = json.loads(SEED.read_text(encoding="utf-8"))
    for fix in seed["fixes"]:
        advices.filter(pk=fix["pk"], advice_text=fix["old"]).update(advice_text=fix["new"])
    advices.bulk_create(
        [advices.model(pk=entry["pk"], **entry["fields"]) for entry in seed["added"]],
        ignore_conflicts=True,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("schedules", "0004_completion_by_task_id"),
    ]

    operations = [
        migrations.RunPython(add_advices, migrations.RunPython.noop),
    ]
