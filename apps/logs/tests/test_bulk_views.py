"""一括ログ記録のテスト。"""

from __future__ import annotations

from django.urls import reverse

from apps.bonsai.models import BonsaiPlant
from apps.logs.models import CareLog


def test_bulk_create_makes_one_log_per_plant(client, user, bonsai_species):
    plants = [
        BonsaiPlant.objects.create(user=user, species=bonsai_species, name=f"松 {i}")
        for i in range(3)
    ]
    client.force_login(user)

    res = client.post(
        reverse("logs:bulk_create"),
        {
            "bonsai": [p.pk for p in plants[:2]],
            "task_type": "watering",
            "performed_at": "2026-04-10T09:00",
            "weather": "",
            "health_evaluation": "",
            "notes": "まとめて潅水",
        },
    )
    assert res.status_code == 302
    logs = CareLog.objects.filter(user=user)
    assert logs.count() == 2
    assert set(logs.values_list("bonsai_id", flat=True)) == {plants[0].pk, plants[1].pk}
    assert all(log.notes == "まとめて潅水" for log in logs)


def test_bulk_create_rejects_other_users_plant(client, user, other_user, bonsai_species):
    mine = BonsaiPlant.objects.create(user=user, species=bonsai_species, name="自分の")
    theirs = BonsaiPlant.objects.create(user=other_user, species=bonsai_species, name="他人の")
    client.force_login(user)

    res = client.post(
        reverse("logs:bulk_create"),
        {
            "bonsai": [mine.pk, theirs.pk],
            "task_type": "watering",
            "performed_at": "2026-04-10T09:00",
        },
    )
    # 選択肢に無い盆栽が含まれるためフォームエラーで再描画される
    assert res.status_code == 200
    assert CareLog.objects.count() == 0


def test_bulk_optional_choices_default_to_unset(client, user, bonsai_species):
    """天候・状態評価を選ばずに送ると空のまま保存される（先頭の値が勝手に入らない）。"""
    plant = BonsaiPlant.objects.create(user=user, species=bonsai_species, name="黒松 太郎")
    client.force_login(user)
    res = client.get(reverse("logs:bulk_create"))
    html = res.content.decode()
    assert '<option value="" selected>未設定</option>' in html

    res = client.post(
        reverse("logs:bulk_create"),
        {"bonsai": [plant.pk], "task_type": "watering", "performed_at": "2026-04-10T09:00"},
    )
    assert res.status_code == 302
    log = CareLog.objects.get(user=user)
    assert log.weather == ""
    assert log.health_evaluation is None


def test_bulk_create_accepts_multiple_task_types(client, user, bonsai_species):
    plants = [
        BonsaiPlant.objects.create(user=user, species=bonsai_species, name=name)
        for name in ("一郎", "二郎")
    ]
    client.force_login(user)
    res = client.post(
        reverse("logs:bulk_create"),
        {
            "bonsai": [p.pk for p in plants],
            "task_type": ["pest_control", "watering"],
            "performed_at": "2026-04-10T09:00",
        },
    )
    assert res.status_code == 302, getattr(res, "context", None)
    logs = list(CareLog.objects.filter(user=user))
    assert len(logs) == 2
    assert {log.task_label for log in logs} == {"潅水・消毒"}


def test_bulk_form_prevents_double_submit(client, user, bonsai_species):
    """二重送信を防ぐ static/js/submit_feedback.js の対象になっている。"""
    BonsaiPlant.objects.create(user=user, species=bonsai_species, name="一郎")
    client.force_login(user)
    html = client.get(reverse("logs:bulk_create")).content.decode()
    assert '<form method="post" data-sending-label="保存中…"' in html
