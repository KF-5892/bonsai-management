"""表示を速く保つための決まりのテスト。"""

from __future__ import annotations

import json
import re
from datetime import date
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.bonsai.models import BonsaiMedia, BonsaiPlant
from apps.logs.models import CareLog
from apps.schedules.services.todos import compose_yearly_summaries


@pytest.fixture(autouse=True)
def _media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def photo(name: str = "photo.jpg") -> SimpleUploadedFile:
    buf = BytesIO()
    Image.new("RGB", (1200, 900), (40, 90, 50)).save(buf, format="JPEG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")


def test_yearly_summary_does_not_query_per_month(user, bonsai_species):
    BonsaiPlant.objects.create(user=user, species=bonsai_species, name="黒松")
    with CaptureQueriesContext(connection) as queries:
        summaries = compose_yearly_summaries(user, date.today().year)
    assert len(summaries) == 12
    # 盆栽・作業・スケジュール・助言・完了を 1 回ずつ（月の数だけ繰り返さない）
    assert len(queries) == 5


def test_gallery_shows_thumbnail_and_links_to_large_photo(client, user, bonsai_species):
    plant = BonsaiPlant.objects.create(user=user, species=bonsai_species, name="黒松")
    media = BonsaiMedia.objects.create(bonsai=plant, image_original=photo())
    client.force_login(user)
    html = client.get(reverse("bonsai:media_gallery", kwargs={"pk": plant.pk})).content.decode()
    assert f'<img src="{media.image_thumbnail.url}"' in html
    assert f'<a href="{media.image_medium.url}"' in html
    assert 'loading="lazy"' in html


def test_log_photo_gets_small_image_for_list(client, user, bonsai_species):
    plant = BonsaiPlant.objects.create(user=user, species=bonsai_species, name="黒松")
    log = CareLog.objects.create(
        bonsai=plant, user=user, performed_at=timezone.now(), photo=photo()
    )
    log.refresh_from_db()
    with Image.open(log.photo_thumbnail) as small, Image.open(log.photo) as original:
        assert max(small.size) == 320
        assert max(original.size) == 1200  # 元の写真はそのまま残す

    client.force_login(user)
    html = client.get(reverse("logs:list")).content.decode()
    assert f'<img src="{log.photo_thumbnail.url}"' in html

    # 写真に触れない保存では作り直さず、写真を外したら一緒に外す
    before = log.photo_thumbnail.name
    log.notes = "追記"
    log.save()
    assert log.photo_thumbnail.name == before
    log.photo = ""
    log.save()
    assert not log.photo_thumbnail


def test_old_log_photo_without_small_image_still_shows(client, user, bonsai_species):
    plant = BonsaiPlant.objects.create(user=user, species=bonsai_species, name="黒松")
    log = CareLog.objects.create(
        bonsai=plant, user=user, performed_at=timezone.now(), photo=photo()
    )
    CareLog.objects.filter(pk=log.pk).update(photo_thumbnail="")
    client.force_login(user)
    assert f'<img src="{log.photo.url}"' in client.get(reverse("logs:list")).content.decode()


def test_prefetch_skips_links_that_change_settings(client, user):
    """先読みは画面を開くのと同じ GET を送る。開くだけで設定が変わるリンクは対象にしない。"""
    assert "speculationrules" not in client.get(reverse("account_login")).content.decode()
    client.force_login(user)
    html = client.get(reverse("schedules:list")).content.decode()
    found = re.search(r'<script type="speculationrules">(.*?)</script>', html, re.DOTALL)
    assert found is not None
    conditions = json.loads(found[1])["prefetch"][0]["where"]["and"]
    assert {"not": {"selector_matches": ".segmented > a"}} in conditions
    assert {"not": {"href_matches": "/accounts/*"}} in conditions
    group_links = re.search(r'<div class="segmented".*?</div>', html, re.DOTALL)
    assert group_links is not None
    assert len(re.findall("view=(?:bonsai|task)", group_links[0])) == 2


def test_browser_shrinks_photos_to_the_size_the_server_keeps(client, settings):
    """端末側の縮小がサーバーの上限より小さいと、保存される写真の画質が落ちる。"""
    script = (settings.BASE_DIR / "static" / "js" / "shrink_photo.js").read_text(encoding="utf-8")
    limit = re.search(r"MAX_LONG_EDGE = (\d+);", script)
    assert limit is not None
    assert int(limit[1]) == settings.BONSAI_IMAGE_MAX_LONG_EDGE

    # 縮小を待ってから送信中表示に進むので、先に読み込む
    html = client.get(reverse("account_login")).content.decode()
    assert html.index("js/shrink_photo.js") < html.index("js/submit_feedback.js")
