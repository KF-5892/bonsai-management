"""メディア（ギャラリー / アップロード / カバー / 削除）と詳細タブのテスト。"""

from __future__ import annotations

from datetime import date, timedelta
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.bonsai.models import BonsaiMedia, BonsaiPlant
from apps.logs.models import CareLog


@pytest.fixture(autouse=True)
def _media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def _image_file(name: str = "test.jpg") -> SimpleUploadedFile:
    """テスト用の小さな JPEG を生成する。"""
    buf = BytesIO()
    Image.new("RGB", (64, 48), (16, 128, 32)).save(buf, format="JPEG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")


def _plant(user, species=None) -> BonsaiPlant:
    return BonsaiPlant.objects.create(user=user, species=species, name="黒松 太郎")


def test_upload_sets_cover_for_first_media(client, user):
    plant = _plant(user)
    client.force_login(user)
    res = client.post(
        reverse("bonsai:media_upload", kwargs={"pk": plant.pk}),
        {"image_original": _image_file(), "caption": "入手直後"},
    )
    assert res.status_code == 302
    media = BonsaiMedia.objects.get(bonsai=plant)
    plant.refresh_from_db()
    assert plant.cover_media_id == media.pk
    # 派生画像も生成されている
    assert media.image_thumbnail
    assert media.image_medium


def test_gallery_groups_by_year_and_month(client, user):
    plant = _plant(user)
    BonsaiMedia.objects.create(
        bonsai=plant, image_original=_image_file("a.jpg"), taken_at=date(2025, 4, 3)
    )
    BonsaiMedia.objects.create(
        bonsai=plant, image_original=_image_file("b.jpg"), taken_at=date(2026, 5, 9)
    )
    client.force_login(user)

    res = client.get(reverse("bonsai:media_gallery", kwargs={"pk": plant.pk}))
    assert res.status_code == 200
    # 既定は最新年
    assert res.context["selected_year"] == 2026
    assert [m for m, _ in res.context["media_by_month"]] == [5]

    res = client.get(reverse("bonsai:media_gallery", kwargs={"pk": plant.pk}), {"year": "2025"})
    assert res.context["selected_year"] == 2025
    assert [m for m, _ in res.context["media_by_month"]] == [4]


def test_set_cover_and_delete(client, user):
    plant = _plant(user)
    first = BonsaiMedia.objects.create(bonsai=plant, image_original=_image_file("a.jpg"))
    second = BonsaiMedia.objects.create(bonsai=plant, image_original=_image_file("b.jpg"))
    plant.cover_media = first
    plant.save(update_fields=["cover_media"])
    client.force_login(user)

    res = client.post(
        reverse("bonsai:media_set_cover", kwargs={"pk": plant.pk, "media_pk": second.pk})
    )
    assert res.status_code == 302
    plant.refresh_from_db()
    assert plant.cover_media_id == second.pk

    # カバーを削除すると残りの写真へ自動的に付け替わる
    res = client.post(
        reverse("bonsai:media_delete", kwargs={"pk": plant.pk, "media_pk": second.pk})
    )
    assert res.status_code == 302
    plant.refresh_from_db()
    assert plant.cover_media_id == first.pk
    assert BonsaiMedia.objects.filter(bonsai=plant).count() == 1


def test_other_user_cannot_upload(client, user, other_user):
    plant = _plant(user)
    client.force_login(other_user)
    res = client.post(
        reverse("bonsai:media_upload", kwargs={"pk": plant.pk}),
        {"image_original": _image_file()},
    )
    assert res.status_code == 404


def test_detail_tabs_render(client, user, bonsai_species):
    plant = _plant(user, bonsai_species)
    client.force_login(user)
    for tab, _label in [
        ("overview", ""),
        ("logs", ""),
        ("schedules", ""),
        ("media", ""),
        ("repotting", ""),
        ("compare", ""),
    ]:
        res = client.get(reverse("bonsai:detail", kwargs={"pk": plant.pk}), {"tab": tab})
        assert res.status_code == 200
        assert res.context["tab"] == tab

    # 未知のタブは概要にフォールバックする
    res = client.get(reverse("bonsai:detail", kwargs={"pk": plant.pk}), {"tab": "unknown"})
    assert res.context["tab"] == "overview"


def test_repotting_tab_shows_last_and_next_estimate(client, user, bonsai_species):
    """針葉樹は最終植え替えの 3 年後を次回目安として表示する。"""
    plant = _plant(user, bonsai_species)  # bonsai_species は conifer
    performed = timezone.now() - timedelta(days=30)
    CareLog.objects.create(user=user, bonsai=plant, task_type="repotting", performed_at=performed)
    client.force_login(user)
    res = client.get(reverse("bonsai:detail", kwargs={"pk": plant.pk}), {"tab": "repotting"})
    assert res.status_code == 200
    assert res.context["last_repot"] is not None
    expected_year = timezone.localtime(performed).date().year + 3
    assert res.context["next_repot_estimate"].year == expected_year


def test_compare_tab_defaults_to_oldest_and_newest(client, user):
    plant = _plant(user)
    oldest = BonsaiMedia.objects.create(bonsai=plant, image_original=_image_file("a.jpg"))
    BonsaiMedia.objects.create(bonsai=plant, image_original=_image_file("b.jpg"))
    newest = BonsaiMedia.objects.create(bonsai=plant, image_original=_image_file("c.jpg"))
    client.force_login(user)

    res = client.get(reverse("bonsai:detail", kwargs={"pk": plant.pk}), {"tab": "compare"})
    assert res.context["compare_before"].pk == oldest.pk
    assert res.context["compare_after"].pk == newest.pk


def test_compare_tab_orders_by_taken_date(client, user):
    """古い写真を後から登録しても、撮影日の古い方を Before にする。"""
    plant = _plant(user)
    days = [date(2026, 4, 1), date(2020, 4, 1), date(2023, 4, 1)]
    new, old, middle = [
        BonsaiMedia.objects.create(bonsai=plant, image_original=_image_file(), taken_at=day)
        for day in days
    ]
    client.force_login(user)
    url = reverse("bonsai:detail", kwargs={"pk": plant.pk})

    res = client.get(url, {"tab": "compare"})
    assert (res.context["compare_before"], res.context["compare_after"]) == (old, new)
    assert res.context["compare_candidates"] == [new, middle, old]

    res = client.get(url, {"tab": "compare", "before": middle.pk})
    assert (res.context["compare_before"], res.context["compare_after"]) == (middle, new)


def test_gallery_orders_by_taken_date_within_month(client, user):
    plant = _plant(user)
    late, early = [
        BonsaiMedia.objects.create(
            bonsai=plant, image_original=_image_file(), taken_at=date(2026, 4, day)
        )
        for day in (20, 5)
    ]
    client.force_login(user)
    res = client.get(reverse("bonsai:media_gallery", kwargs={"pk": plant.pk}))
    assert res.context["media_by_month"] == [(4, [late, early])]


@pytest.mark.parametrize("name", ["bonsai:media_set_cover", "bonsai:media_delete"])
def test_expired_login_returns_to_the_gallery(client, user, name):
    """ログインが切れた状態で押しても、ログイン後に 405 にならず、元の画面へ戻る。"""
    plant = _plant(user)
    media = BonsaiMedia.objects.create(bonsai=plant, image_original=_image_file())
    gallery = reverse("bonsai:media_gallery", kwargs={"pk": plant.pk})
    client.force_login(user)
    assert f'name="next" value="{gallery}"' in client.get(gallery).content.decode()
    client.logout()

    res = client.post(
        reverse(name, kwargs={"pk": plant.pk, "media_pk": media.pk}), {"next": gallery}
    )
    assert res.status_code == 302
    assert res.url.endswith(f"?next={gallery}")
    assert BonsaiMedia.objects.filter(pk=media.pk).exists()


def test_quick_log_forms_block_double_submit(client, user):
    plant = _plant(user)
    client.force_login(user)
    html = client.get(reverse("bonsai:detail", kwargs={"pk": plant.pk})).content.decode()
    assert html.count("data-submit-once") == 3
