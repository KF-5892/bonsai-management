"""稼働中の DB に、追加した品種と、未登録だった月別作業を届ける。

初期データは DB が空のときにしか投入されない（bootstrap）ため、1 回だけここで補う。
管理画面で編集した内容は上書きしない。
"""

import json
from pathlib import Path

from django.db import migrations

# この時点の形の初期データ。以後の fixture の変更に影響されないよう、写しを持つ
SEED = Path(__file__).resolve().with_name("0003_species.json")


def expand_species(apps, schema_editor):
    species = apps.get_model("bonsai", "BonsaiSpecies").objects.using(schema_editor.connection.alias)
    if not species.exists():
        return  # 新しい DB。このあと bootstrap / loaddata が全件を投入する
    known = list(species.values_list("pk", "slug", "name"))
    pks, slugs, names = (set(column) for column in zip(*known, strict=True))
    for entry in json.loads(SEED.read_text(encoding="utf-8")):
        fields = {k: v for k, v in entry["fields"].items() if k not in {"created_at", "updated_at"}}
        if fields["slug"] in slugs:
            species.filter(slug=fields["slug"], monthly_tasks=[]).update(
                monthly_tasks=fields["monthly_tasks"]
            )
        elif entry["pk"] not in pks and fields["name"] not in names:
            species.create(pk=entry["pk"], **fields)


class Migration(migrations.Migration):

    dependencies = [
        ("bonsai", "0002_viewing_seasons_region"),
    ]

    operations = [
        migrations.RunPython(expand_species, migrations.RunPython.noop),
    ]
