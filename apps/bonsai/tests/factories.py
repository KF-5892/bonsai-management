"""テスト用のデータ作成。"""

from __future__ import annotations

from typing import Any

from apps.bonsai.models import BonsaiSpecies, Jun, SpeciesTask, SpeciesViewingSeason
from apps.bonsai.species_ids import species_task_id

PERIODS = {str(jun.label): jun.value for jun in Jun}


def make_viewing(species: BonsaiSpecies | None = None, **fields: Any) -> SpeciesViewingSeason:
    """見ごろを組み立てる（保存しない）。旬は「上旬」などの表示名で渡す。"""
    for key in ("start_period", "end_period"):
        fields[key] = PERIODS[fields[key]]
    return SpeciesViewingSeason(species=species, **fields)


def create_species(
    *, tasks: list[dict[str, Any]] = (), viewings: list[dict[str, Any]] = (), **fields: Any
) -> BonsaiSpecies:
    """品種を、作業と見ごろごと作る。作業の ID は、JSON から移した行と同じ決め方にする。"""
    species = BonsaiSpecies.objects.create(**fields)
    for index, task in enumerate(tasks):
        period = task.get("period")
        SpeciesTask.objects.create(
            id=species_task_id(species.id, index),
            species=species,
            **{**task, "period": PERIODS[period] if period else None},
        )
    for viewing in viewings:
        make_viewing(species, **viewing).save()
    return species
