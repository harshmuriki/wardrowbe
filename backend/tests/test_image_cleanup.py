import asyncio
import base64
import io
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.item import ClothingItem, ItemStatus
from app.services import image_cleanup
from app.services.ai_service import ClothingTags
from app.services.image_service import ImageService
from app.workers import tagging
from tests.test_tagging_durability import _image_bytes


def _jpeg(color=(200, 30, 30), size=(64, 96)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "storage_path", str(tmp_path))
    return tmp_path


@pytest.fixture
def stub_ai(monkeypatch):
    analyzed: list[Path] = []

    class _StubAI:
        def __init__(self, *args, **kwargs):
            pass

        async def analyze_image(self, path, locale="en", extra_image_paths=()):
            analyzed.append(Path(path))
            return ClothingTags(type="shirt", primary_color="blue", colors=["blue"], confidence=0.9)

    monkeypatch.setattr(tagging, "AIService", _StubAI)
    return analyzed


async def _uploaded_item(db_session: AsyncSession, user, storage: Path, **extra) -> ClothingItem:
    paths = await ImageService(str(storage)).process_and_store(
        user_id=user.id, image_data=_jpeg((20, 60, 200)), original_filename="up.jpg"
    )
    paths.pop("image_hash", None)
    item = ClothingItem(
        user_id=user.id, type="unknown", status=ItemStatus.processing, **paths, **extra
    )
    db_session.add(item)
    await db_session.commit()
    return item


async def _run(db_session: AsyncSession, item: ClothingItem, storage: Path, **kwargs):
    with (
        patch("app.workers.tagging.get_db_session", return_value=db_session),
        patch.object(db_session, "close", new_callable=AsyncMock),
    ):
        result = await tagging.tag_item_image(
            {"job_try": 1}, str(item.id), str(storage / item.image_path), **kwargs
        )
    await db_session.refresh(item)
    return result


class TestCleanUpPhoto:
    def test_posts_edit_and_decodes_the_result(self, tmp_path, monkeypatch):
        settings = get_settings()
        monkeypatch.setattr(settings, "ai_base_url", "http://ai.test/v1/")
        monkeypatch.setattr(settings, "ai_api_key", "k")
        photo = tmp_path / "p.jpg"
        photo.write_bytes(_jpeg())
        seen = {}

        def fake_post(url, *, headers, data, files, timeout):
            seen.update(url=url, auth=headers["Authorization"], data=data, file=files["image"])
            return httpx.Response(
                200,
                json={"data": [{"b64_json": base64.b64encode(_jpeg((0, 255, 0))).decode()}]},
                request=httpx.Request("POST", url),
            )

        monkeypatch.setattr(image_cleanup.httpx, "post", fake_post)
        result = image_cleanup.clean_up_photo(photo)

        assert seen["url"] == "http://ai.test/v1/images/edits"
        assert seen["auth"] == "Bearer k"
        assert seen["data"]["model"] == settings.image_cleanup_model
        assert seen["data"]["prompt"] == image_cleanup.CLEANUP_PROMPT
        assert seen["file"][2] == "image/jpeg"
        assert result.size == (64, 96)

    def test_dedicated_endpoint_overrides_the_ai_one(self, monkeypatch):
        settings = get_settings()
        monkeypatch.setattr(settings, "ai_base_url", "http://ai.test/v1")
        monkeypatch.setattr(settings, "ai_api_key", "k")
        monkeypatch.setattr(settings, "image_cleanup_base_url", "http://img.test/v1")
        monkeypatch.setattr(settings, "image_cleanup_api_key", "k2")
        assert image_cleanup._endpoint() == ("http://img.test/v1", "k2")

    def test_missing_key_is_reported(self, tmp_path, monkeypatch):
        settings = get_settings()
        monkeypatch.setattr(settings, "ai_api_key", None)
        monkeypatch.setattr(settings, "image_cleanup_api_key", None)
        with pytest.raises(image_cleanup.ImageCleanupUnavailableError):
            image_cleanup.clean_up_photo(tmp_path / "p.jpg")


class TestCleanupBeforeTagging:
    @pytest.mark.asyncio
    async def test_tags_the_cleaned_photo_and_keeps_the_upload(
        self, db_session, test_user, storage, stub_ai, monkeypatch
    ):
        item = await _uploaded_item(db_session, test_user, storage)
        upload = item.image_path
        old_variants = [storage / item.medium_path, storage / item.thumbnail_path]
        monkeypatch.setattr(
            tagging, "clean_up_photo", lambda path: Image.new("RGB", (80, 80), "white")
        )

        result = await _run(db_session, item, storage, cleanup=True)

        assert result["status"] == "success"
        assert item.original_image_path == upload
        assert item.image_path != upload
        assert stub_ai == [storage / item.image_path]
        assert (storage / upload).exists()
        assert (storage / item.image_path).exists()
        assert not any(p.exists() for p in old_variants)
        assert item.status == ItemStatus.ready
        assert item.type == "shirt"

    @pytest.mark.asyncio
    async def test_skips_items_that_already_have_an_original(
        self, db_session, test_user, storage, stub_ai, monkeypatch
    ):
        item = await _uploaded_item(db_session, test_user, storage)
        item.original_image_path = item.image_path
        await db_session.commit()
        calls = []
        monkeypatch.setattr(tagging, "clean_up_photo", lambda path: calls.append(path))

        await _run(db_session, item, storage, cleanup=True)

        assert calls == []
        assert stub_ai == [storage / item.image_path]

    @pytest.mark.asyncio
    async def test_not_run_without_the_flag(
        self, db_session, test_user, storage, stub_ai, monkeypatch
    ):
        item = await _uploaded_item(db_session, test_user, storage)
        calls = []
        monkeypatch.setattr(tagging, "clean_up_photo", lambda path: calls.append(path))

        await _run(db_session, item, storage)

        assert calls == []
        assert item.original_image_path is None

    @pytest.mark.asyncio
    async def test_failed_cleanup_still_tags_the_upload(
        self, db_session, test_user, storage, stub_ai, monkeypatch
    ):
        item = await _uploaded_item(db_session, test_user, storage)
        upload = item.image_path

        def boom(path):
            raise httpx.ConnectError("down")

        monkeypatch.setattr(tagging, "clean_up_photo", boom)

        result = await _run(db_session, item, storage, cleanup=True)

        assert result["status"] == "success"
        assert item.image_path == upload
        assert item.original_image_path is None
        assert stub_ai == [storage / upload]
        assert item.status == ItemStatus.ready


class TestUploadsRequestCleanup:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("enabled", [True, False])
    async def test_flag_follows_setting(
        self, client: AsyncClient, auth_headers, monkeypatch, enabled
    ):
        from app.api import items as items_api

        monkeypatch.setattr(items_api.settings, "image_cleanup_on_upload", enabled)
        calls = []

        async def enqueue_job(*args, **kwargs):
            calls.append(kwargs)
            job = AsyncMock()
            job.job_id = str(uuid4())
            return job

        pool = AsyncMock()
        pool.enqueue_job.side_effect = enqueue_job
        with patch("app.api.items.create_pool", new_callable=AsyncMock, return_value=pool):
            one = await client.post(
                "/api/v1/items",
                files={"image": ("a.jpg", _image_bytes(41), "image/jpeg")},
                headers=auth_headers,
            )
            bulk = await client.post(
                "/api/v1/items/bulk",
                files=[("images", ("b.jpg", _image_bytes(42), "image/jpeg"))],
                headers=auth_headers,
            )

        assert one.status_code == 201 and bulk.status_code == 201
        assert [c["cleanup"] for c in calls] == [enabled, enabled]

    @pytest.mark.asyncio
    async def test_reanalysis_never_requests_cleanup(
        self, client: AsyncClient, auth_headers, db_session, test_user, monkeypatch
    ):
        from app.api import items as items_api

        monkeypatch.setattr(items_api.settings, "image_cleanup_on_upload", True)
        item = ClothingItem(
            user_id=test_user.id, type="shirt", image_path="x/y.jpg", status=ItemStatus.ready
        )
        db_session.add(item)
        await db_session.commit()
        calls = []

        async def enqueue_job(*args, **kwargs):
            calls.append(kwargs)
            job = AsyncMock()
            job.job_id = str(uuid4())
            return job

        pool = AsyncMock()
        pool.enqueue_job.side_effect = enqueue_job
        with patch("app.api.items.create_pool", new_callable=AsyncMock, return_value=pool):
            await client.post(f"/api/v1/items/{item.id}/analyze", headers=auth_headers)

        assert all(not c.get("cleanup") for c in calls)


def test_store_cleaned_keeps_the_upload_as_backup(tmp_path):
    service = ImageService(str(tmp_path))
    (tmp_path / "u").mkdir()
    written = service.store_cleaned(Image.new("RGBA", (50, 50), (0, 0, 0, 0)), "u/up.jpg")
    assert written["original_image_path"] == "u/up.jpg"
    assert written["image_path"].startswith("u/")
    assert Image.open(tmp_path / written["image_path"]).getpixel((5, 5)) == (255, 255, 255)


class TestCleanupRetriesAndFailures:
    @pytest.mark.asyncio
    async def test_a_retry_does_not_pay_for_the_cleanup_again(
        self, db_session, test_user, storage, stub_ai, monkeypatch
    ):
        item = await _uploaded_item(db_session, test_user, storage)
        calls = []
        monkeypatch.setattr(tagging, "clean_up_photo", lambda path: calls.append(path))

        with (
            patch("app.workers.tagging.get_db_session", return_value=db_session),
            patch.object(db_session, "close", new_callable=AsyncMock),
        ):
            result = await tagging.tag_item_image(
                {"job_try": 2}, str(item.id), str(storage / item.image_path), cleanup=True
            )

        assert result["status"] == "success"
        assert calls == []

    @pytest.mark.asyncio
    async def test_a_failed_swap_removes_the_cleaned_files(
        self, db_session, test_user, storage, stub_ai, monkeypatch
    ):
        item = await _uploaded_item(db_session, test_user, storage)
        upload = item.image_path
        before = set(storage.rglob("*.jpg"))
        monkeypatch.setattr(
            tagging, "clean_up_photo", lambda path: Image.new("RGB", (80, 80), "white")
        )
        real_execute = db_session.execute

        async def failing_swap(statement, *args, **kwargs):
            if getattr(statement, "is_update", False) and "original_image_path" in str(statement):
                raise RuntimeError("database went away")
            return await real_execute(statement, *args, **kwargs)

        monkeypatch.setattr(db_session, "execute", failing_swap)
        result = await _run(db_session, item, storage, cleanup=True)

        assert result["status"] == "success"
        assert item.image_path == upload
        assert set(storage.rglob("*.jpg")) == before
        assert stub_ai == [storage / upload]

    @pytest.mark.asyncio
    async def test_a_cancelled_swap_removes_the_cleaned_files_and_stays_cancelled(
        self, db_session, test_user, storage, monkeypatch
    ):
        item = await _uploaded_item(db_session, test_user, storage)
        old = {
            "image_path": item.image_path,
            "medium_path": item.medium_path,
            "thumbnail_path": item.thumbnail_path,
            "original_image_path": None,
        }
        before = set(storage.rglob("*.jpg"))
        monkeypatch.setattr(
            tagging, "clean_up_photo", lambda path: Image.new("RGB", (80, 80), "white")
        )

        async def cancelled(*args, **kwargs):
            raise asyncio.CancelledError

        monkeypatch.setattr(db_session, "execute", cancelled)
        with (
            patch("app.workers.tagging.get_db_session", return_value=db_session),
            patch.object(db_session, "close", new_callable=AsyncMock),
            pytest.raises(asyncio.CancelledError),
        ):
            await tagging._clean_up_before_tagging(
                {"job_try": 1}, str(item.id), old, storage / item.image_path
            )

        assert set(storage.rglob("*.jpg")) == before


class TestCallBudgetAfterCleanup:
    def _service(self, endpoints: int):
        return type("S", (), {"_endpoints": [None] * endpoints})()

    def test_cleanup_time_does_not_shrink_a_budget_the_job_timeout_does_not_bind(self, monkeypatch):
        settings = get_settings()
        monkeypatch.setattr(settings, "ai_timeout", 10)
        monkeypatch.setattr(settings, "ai_max_retries", 2)
        # raw = 1 * 2 * 2 * 10 = 40s, far below job_timeout (600s).
        assert tagging._tagging_call_budget(self._service(1), 100) == 40

    def test_cleanup_time_comes_off_the_job_timeout_clamp(self, monkeypatch):
        settings = get_settings()
        monkeypatch.setattr(settings, "ai_timeout", 100)
        monkeypatch.setattr(settings, "ai_max_retries", 3)
        timeout = tagging.worker_job_timeout_seconds()
        clamp = timeout - tagging.CALL_BUDGET_MARGIN_SECONDS
        assert tagging._tagging_call_budget(self._service(5)) == clamp
        assert tagging._tagging_call_budget(self._service(5), 120) == clamp - 120

    def test_never_below_the_minimum(self, monkeypatch):
        timeout = tagging.worker_job_timeout_seconds()
        assert (
            tagging._tagging_call_budget(self._service(5), timeout)
            == tagging.MIN_CALL_BUDGET_SECONDS
        )
