"""行を消したとき・画像を差し替えたときに、保存先の画像ファイルも消えることのテスト。"""

from __future__ import annotations

from io import BytesIO

import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.urls import reverse
from PIL import Image

from apps.bonsai.models import BonsaiMedia, BonsaiPlant
from apps.logs.models import CareLog


@pytest.fixture(autouse=True)
def _media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def commit(django_capture_on_commit_callbacks):
    """トランザクションの確定後に動く処理まで実行する。"""
    return lambda: django_capture_on_commit_callbacks(execute=True)


def photo(name: str = "photo.jpg") -> SimpleUploadedFile:
    buf = BytesIO()
    Image.new("RGB", (1200, 900), (40, 90, 50)).save(buf, format="JPEG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")


@pytest.fixture
def plant(user):
    return BonsaiPlant.objects.create(user=user, name="太郎")


def media_files(media: BonsaiMedia) -> list[str]:
    return [media.image_original.name, media.image_medium.name, media.image_thumbnail.name]


def log_files(log: CareLog) -> list[str]:
    return [log.photo.name, log.photo_thumbnail.name]


def exist(names: list[str]) -> list[bool]:
    assert all(names)
    return [default_storage.exists(name) for name in names]


def test_deleting_a_photo_removes_its_three_files(client, user, plant, commit):
    media = BonsaiMedia.objects.create(bonsai=plant, image_original=photo())
    other = BonsaiMedia.objects.create(bonsai=plant, image_original=photo())
    names = media_files(media)
    assert exist(names) == [True] * 3

    client.force_login(user)
    with commit():
        client.post(reverse("bonsai:media_delete", kwargs={"pk": plant.pk, "media_pk": media.pk}))
    assert exist(names) == [False] * 3
    assert exist(media_files(other)) == [True] * 3


def test_deleting_a_plant_removes_files_of_its_photos_and_logs(client, user, plant, commit):
    media = BonsaiMedia.objects.create(bonsai=plant, image_original=photo())
    log = CareLog.objects.create(user=user, bonsai=plant, task_type="watering", photo=photo())
    kept_plant = BonsaiPlant.objects.create(user=user, name="次郎")
    kept = BonsaiMedia.objects.create(bonsai=kept_plant, image_original=photo())
    names = media_files(media) + log_files(log)

    client.force_login(user)
    with commit():
        client.post(reverse("bonsai:delete", kwargs={"pk": plant.pk}))
    assert not BonsaiPlant.objects.filter(pk=plant.pk).exists()
    assert exist(names) == [False] * 5
    assert exist(media_files(kept)) == [True] * 3


def test_deleting_a_log_removes_its_photo(client, user, plant, commit):
    log = CareLog.objects.create(user=user, bonsai=plant, task_type="watering", photo=photo())
    names = log_files(log)

    client.force_login(user)
    with commit():
        client.post(reverse("logs:delete", kwargs={"pk": log.pk}))
    assert exist(names) == [False] * 2


def test_replacing_or_clearing_a_log_photo_removes_the_old_files(user, plant, commit):
    log = CareLog.objects.create(user=user, bonsai=plant, task_type="watering", photo=photo())
    first = log_files(log)

    with commit():
        log.photo = photo("new.jpg")
        log.save()
    second = log_files(log)
    assert exist(first) == [False] * 2
    assert exist(second) == [True] * 2

    with commit():
        log.notes = "メモだけ変える"
        log.save()
    assert exist(second) == [True] * 2

    with commit():
        log.photo = ""
        log.save()
    assert exist(second) == [False] * 2


def test_files_stay_when_the_delete_is_rolled_back(user, plant, commit):
    media = BonsaiMedia.objects.create(bonsai=plant, image_original=photo())
    names = media_files(media)

    class Cancel(Exception):
        pass

    with commit(), pytest.raises(Cancel), transaction.atomic():
        plant.delete()
        raise Cancel
    assert BonsaiMedia.objects.filter(pk=media.pk).exists()
    assert exist(names) == [True] * 3


def test_file_stays_while_another_row_uses_it(user, plant, commit):
    media = BonsaiMedia.objects.create(bonsai=plant, image_original=photo())
    twin = BonsaiMedia.objects.create(bonsai=plant, image_original=photo())
    BonsaiMedia.objects.filter(pk=twin.pk).update(image_original=media.image_original.name)

    with commit():
        media.delete()
    assert default_storage.exists(media.image_original.name)
    assert not default_storage.exists(media.image_medium.name)


def test_storage_error_does_not_break_the_delete(client, user, plant, commit, monkeypatch):
    media = BonsaiMedia.objects.create(bonsai=plant, image_original=photo())

    def fail(name):
        raise OSError("保存先に接続できない")

    monkeypatch.setattr(default_storage, "delete", fail)
    client.force_login(user)
    with commit():
        res = client.post(
            reverse("bonsai:media_delete", kwargs={"pk": plant.pk, "media_pk": media.pk})
        )
    assert res.status_code == 302
    assert not BonsaiMedia.objects.filter(pk=media.pk).exists()
