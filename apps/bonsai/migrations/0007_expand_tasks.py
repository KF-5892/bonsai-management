"""稼働中の DB に、追加した品種・月別作業・見ごろと、作業の誤りの修正を届ける。

初期データは DB が空のときにしか投入されない（bootstrap）ため、1 回だけここで補う。
管理画面で編集・削除・追加した内容は変えない。
"""

import json
from pathlib import Path

from django.db import migrations

# この時点の追加・修正の写し。以後の fixture の変更に影響されない
SEED = Path(__file__).resolve().with_name("0007_species.json")
TIMESTAMPS = {"created_at", "updated_at"}


def _row_fields(fields):
    """外部キーを ``species`` から ``species_id`` に読み替える。"""
    return {("species_id" if k == "species" else k): v for k, v in fields.items()}


def expand_tasks(apps, schema_editor):
    alias = schema_editor.connection.alias

    def manager(name):
        return apps.get_model("bonsai", name).objects.using(alias)

    species, tasks, viewings = (
        manager(name) for name in ("BonsaiSpecies", "SpeciesTask", "SpeciesViewingSeason")
    )
    if not species.exists():
        return  # 新しい DB。このあと bootstrap / loaddata が全件を投入する
    seed = json.loads(SEED.read_text(encoding="utf-8"))

    # 1 か所でも編集されていれば old と一致しないので、触らない
    for fix in seed["fixes"]:
        tasks.filter(pk=fix["pk"], **_row_fields(fix["old"])).update(**_row_fields(fix["new"]))

    pks, slugs, names = (
        set(column) for column in zip(*species.values_list("pk", "slug", "name"), strict=True)
    )
    for entry in seed["species"]:
        fields = {k: v for k, v in entry["fields"].items() if k not in TIMESTAMPS}
        if entry["pk"] not in pks and fields["slug"] not in slugs and fields["name"] not in names:
            species.create(pk=entry["pk"], **fields)
            pks.add(entry["pk"])

    for model, key, entries in (
        (tasks, ("species_id", "month", "task_type"), seed["tasks"]),
        (viewings, ("species_id", "kind"), seed["viewings"]),
    ):
        # 管理者が先に同じ作業・見ごろを登録していれば、二重にしない
        known = set(model.values_list(*key))
        rows = [(e["pk"], _row_fields(e["fields"])) for e in entries]
        model.bulk_create(
            [
                model.model(pk=pk, **fields)
                for pk, fields in rows
                if fields["species_id"] in pks and tuple(fields[k] for k in key) not in known
            ],
            ignore_conflicts=True,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("bonsai", "0006_drop_species_json"),
    ]

    operations = [
        migrations.RunPython(expand_tasks, migrations.RunPython.noop),
    ]
