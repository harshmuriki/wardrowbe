"""Regression tests for item, upload and outfit endpoints that lost data or answered 500."""

from datetime import date
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.item import ClothingItem, ItemImage, ItemStatus, ProcessingKind
from app.models.outfit import Outfit, OutfitSource, OutfitStatus
from app.schemas.item import ItemCreate
from app.services.image_service import ImageService
from app.services.item_service import ItemService
from tests.test_tagging_durability import _image_bytes


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "storage_path", str(tmp_path))
    return tmp_path


async def _stored_item(
    db_session: AsyncSession, user, storage: Path, seed: int, **extra
) -> ClothingItem:
    paths = await ImageService(str(storage)).process_and_store(
        user_id=user.id, image_data=_image_bytes(seed), original_filename="up.jpg"
    )
    item = ClothingItem(
        user_id=user.id,
        type="shirt",
        status=extra.pop("status", ItemStatus.ready),
        **paths,
        **extra,
    )
    db_session.add(item)
    await db_session.commit()
    return item


class TestBulkUploadDurability:
    async def test_an_upload_key_conflict_keeps_the_items_already_reported_saved(
        self, client: AsyncClient, auth_headers, test_user, db_session, session_maker, storage
    ):
        user_id = test_user.id
        # Another request already saved the middle file under its key.
        winner = await ItemService(db_session).create(
            user_id=user_id,
            item_data=ItemCreate(),
            image_paths={"image_path": "seed.jpg"},
            upload_key="taken",
        )
        await db_session.commit()
        winner_id = winner.id

        real_lookup = ItemService.find_by_upload_key
        missed: set[str] = set()

        async def racing_lookup(self, uid, key):
            # The pre-check runs before the other request commits.
            if key == "taken" and key not in missed:
                missed.add(key)
                return None
            return await real_lookup(self, uid, key)

        with patch("app.api.items.ItemService.find_by_upload_key", new=racing_lookup):
            response = await client.post(
                "/api/v1/items/bulk",
                files=[
                    ("images", ("a.jpg", _image_bytes(1), "image/jpeg")),
                    ("images", ("b.jpg", _image_bytes(2), "image/jpeg")),
                    ("images", ("c.jpg", _image_bytes(3), "image/jpeg")),
                ],
                data={"upload_keys": ["first", "taken", "last"], "skip_ai": "true"},
                headers=auth_headers,
            )

        assert response.status_code == 201
        results = response.json()["results"]
        assert [r["success"] for r in results] == [True, True, True]
        assert results[1]["existing_item_id"] == str(winner_id)

        async with session_maker() as fresh:
            saved = dict(
                (
                    await fresh.execute(
                        select(ClothingItem.upload_key, ClothingItem.id).where(
                            ClothingItem.user_id == user_id
                        )
                    )
                ).all()
            )
        assert set(saved) == {"first", "taken", "last"}
        assert saved["first"] == UUID(results[0]["item"]["id"])
        assert saved["last"] == UUID(results[2]["item"]["id"])
        # The conflicting file's own copy was removed; the saved items' files remain.
        stored = {p.name for p in storage.rglob("*.jpg")}
        assert len(stored) == 6

    async def test_an_overlong_upload_key_is_refused_not_a_server_error(
        self, client: AsyncClient, auth_headers, storage
    ):
        response = await client.post(
            "/api/v1/items/bulk",
            files=[("images", ("a.jpg", _image_bytes(1), "image/jpeg"))],
            data={"upload_keys": "k" * 65, "skip_ai": "true"},
            headers=auth_headers,
        )
        assert response.status_code == 422
        assert response.json()["error_code"] == "VALIDATION_ERROR"


class TestRestore:
    async def test_restore_of_a_live_item_leaves_its_running_job_alone(
        self, client: AsyncClient, auth_headers, test_user, db_session
    ):
        item = ClothingItem(
            user_id=test_user.id,
            type="shirt",
            image_path="x.jpg",
            status=ItemStatus.processing,
            processing_kind=ProcessingKind.rotate,
            ai_job_id="job-1",
        )
        db_session.add(item)
        await db_session.commit()
        item_id = item.id

        response = await client.post(f"/api/v1/items/{item_id}/restore", headers=auth_headers)

        assert response.status_code == 200
        db_session.expire_all()
        item = await db_session.get(ClothingItem, item_id)
        assert item.status == ItemStatus.processing
        assert item.processing_kind == ProcessingKind.rotate
        assert item.ai_job_id == "job-1"

    async def test_restore_of_an_archived_item_makes_it_ready(
        self, client: AsyncClient, auth_headers, test_user, db_session
    ):
        item = ClothingItem(
            user_id=test_user.id,
            type="shirt",
            image_path="x.jpg",
            status=ItemStatus.archived,
            is_archived=True,
        )
        db_session.add(item)
        await db_session.commit()

        response = await client.post(f"/api/v1/items/{item.id}/restore", headers=auth_headers)

        assert response.status_code == 200
        assert response.json()["status"] == "ready"
        assert response.json()["is_archived"] is False


class TestDeleteRemovesEveryFile:
    async def _with_extra_photo(self, db_session, test_user, storage, seed):
        item = await _stored_item(db_session, test_user, storage, seed)
        extra = await ImageService(str(storage)).process_and_store(
            user_id=test_user.id, image_data=_image_bytes(seed + 100), original_filename="e.jpg"
        )
        extra.pop("image_hash")
        db_session.add(ItemImage(item_id=item.id, position=0, **extra))
        await db_session.commit()
        return item

    async def test_delete_removes_the_extra_photos(
        self, client: AsyncClient, auth_headers, test_user, db_session, storage
    ):
        item = await self._with_extra_photo(db_session, test_user, storage, 1)
        assert len(list(storage.rglob("*.jpg"))) == 6

        response = await client.delete(f"/api/v1/items/{item.id}", headers=auth_headers)

        assert response.status_code == 204
        assert list(storage.rglob("*.jpg")) == []

    async def test_bulk_delete_removes_the_extra_photos(
        self, client: AsyncClient, auth_headers, test_user, db_session, storage
    ):
        first = await self._with_extra_photo(db_session, test_user, storage, 1)
        second = await self._with_extra_photo(db_session, test_user, storage, 2)

        response = await client.post(
            "/api/v1/items/bulk/delete",
            json={"item_ids": [str(first.id), str(second.id)]},
            headers=auth_headers,
        )

        assert response.status_code == 200
        assert response.json()["deleted"] == 2
        assert list(storage.rglob("*.jpg")) == []


class TestDuplicateDetection:
    async def test_still_detects_a_duplicate_when_two_items_share_the_hash(
        self, client: AsyncClient, auth_headers, test_user, db_session, storage
    ):
        photo = _image_bytes(7)
        image_hash = ImageService(str(storage)).compute_phash(photo, "a.jpg")
        for _ in range(2):
            db_session.add(
                ClothingItem(
                    user_id=test_user.id,
                    type="shirt",
                    image_path=f"{uuid4()}.jpg",
                    image_hash=image_hash,
                    status=ItemStatus.ready,
                )
            )
        await db_session.commit()

        single = await client.post(
            "/api/v1/items",
            files={"image": ("a.jpg", photo, "image/jpeg")},
            data={"skip_ai": "true"},
            headers=auth_headers,
        )
        bulk = await client.post(
            "/api/v1/items/bulk",
            files=[("images", ("a.jpg", photo, "image/jpeg"))],
            data={"skip_ai": "true"},
            headers=auth_headers,
        )

        assert single.status_code == 409
        assert single.json()["error_code"] == "DUPLICATE_ITEM"
        assert bulk.json()["results"][0]["error_code"] == "duplicate"

    async def test_replacing_a_photo_with_another_items_photo_is_refused(
        self, client: AsyncClient, auth_headers, test_user, db_session, storage
    ):
        other = await _stored_item(db_session, test_user, storage, 1)
        item = await _stored_item(db_session, test_user, storage, 2)
        item_id, before = item.id, item.image_path
        assert other.image_hash

        response = await client.put(
            f"/api/v1/items/{item_id}/image",
            files={"image": ("a.jpg", _image_bytes(1), "image/jpeg")},
            headers=auth_headers,
        )

        assert response.status_code == 409
        assert response.json()["error_code"] == "DUPLICATE_ITEM"
        db_session.expire_all()
        assert (await db_session.get(ClothingItem, item_id)).image_path == before

    async def test_replacing_a_photo_with_the_same_photo_is_allowed(
        self, client: AsyncClient, auth_headers, test_user, db_session, storage
    ):
        item = await _stored_item(db_session, test_user, storage, 2)

        response = await client.put(
            f"/api/v1/items/{item.id}/image",
            files={"image": ("a.jpg", _image_bytes(2), "image/jpeg")},
            headers=auth_headers,
        )

        assert response.status_code == 200

    async def test_replacing_the_photo_of_an_archived_item_is_refused(
        self, client: AsyncClient, auth_headers, test_user, db_session, storage
    ):
        item = await _stored_item(
            db_session, test_user, storage, 2, is_archived=True, status=ItemStatus.archived
        )

        response = await client.put(
            f"/api/v1/items/{item.id}/image",
            files={"image": ("a.jpg", _image_bytes(3), "image/jpeg")},
            headers=auth_headers,
        )

        assert response.status_code == 409
        assert response.json()["error_code"] == "ITEM_ARCHIVED"


class TestSetPrimary:
    async def test_swap_takes_the_new_photos_hash_and_drops_the_old_backup(
        self, client: AsyncClient, auth_headers, test_user, db_session, storage
    ):
        service = ImageService(str(storage))
        item = await _stored_item(db_session, test_user, storage, 1)
        backup = item.image_path
        # A background removal ran: the item shows a cut-out, the upload is the backup.
        cut = await service.process_and_store(
            user_id=test_user.id, image_data=_image_bytes(5), original_filename="c.jpg"
        )
        cut.pop("image_hash")
        old_primary = cut["image_path"]
        item.original_image_path = backup
        for key, value in cut.items():
            setattr(item, key, value)
        extra = await service.process_and_store(
            user_id=test_user.id, image_data=_image_bytes(9), original_filename="e.jpg"
        )
        extra_hash = extra.pop("image_hash")
        image = ItemImage(item_id=item.id, position=0, **extra)
        db_session.add(image)
        await db_session.commit()
        item_id, image_id = item.id, image.id

        response = await client.post(
            f"/api/v1/items/{item_id}/images/{image_id}/set-primary", headers=auth_headers
        )

        assert response.status_code == 200, response.text
        db_session.expire_all()
        item = await db_session.get(ClothingItem, item_id)
        image = await db_session.get(ItemImage, image_id)
        assert item.image_path == extra["image_path"]
        assert item.image_hash == extra_hash
        assert item.original_image_path is None
        assert image.image_path == old_primary
        assert not (storage / backup).exists()

    async def test_refused_while_an_image_job_owns_the_photo(
        self, client: AsyncClient, auth_headers, test_user, db_session
    ):
        item = ClothingItem(
            user_id=test_user.id,
            type="shirt",
            image_path="a.jpg",
            status=ItemStatus.processing,
            processing_kind=ProcessingKind.rotate,
        )
        db_session.add(item)
        await db_session.flush()
        image = ItemImage(item_id=item.id, image_path="b.jpg", position=0)
        db_session.add(image)
        await db_session.commit()
        item_id = item.id

        response = await client.post(
            f"/api/v1/items/{item_id}/images/{image.id}/set-primary", headers=auth_headers
        )

        assert response.status_code == 409
        assert response.json()["error_code"] == "ITEM_BUSY"
        db_session.expire_all()
        assert (await db_session.get(ClothingItem, item_id)).image_path == "a.jpg"


class TestInputsThatUsedToFail:
    async def test_truncated_jpeg_is_a_bad_request(
        self, client: AsyncClient, auth_headers, storage
    ):
        photo = _image_bytes(3)
        response = await client.post(
            "/api/v1/items",
            files={"image": ("a.jpg", photo[:-200], "image/jpeg")},
            data={"skip_ai": "true"},
            headers=auth_headers,
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "IMAGE_PROCESSING_FAILED"
        assert list(storage.rglob("*.jpg")) == []

    @pytest.mark.parametrize(
        "body",
        [
            {"type": None},
            {"purchase_price": 1e30},
            {"wash_interval": 2**40},
            {"name": "bad\u0000name"},
        ],
        ids=["null-type", "huge-price", "huge-wash-interval", "nul-in-name"],
    )
    async def test_patch_rejects_values_the_columns_cannot_hold(
        self, client: AsyncClient, auth_headers, test_user, db_session, body
    ):
        item = ClothingItem(
            user_id=test_user.id, type="shirt", image_path="x.jpg", status=ItemStatus.ready
        )
        db_session.add(item)
        await db_session.commit()

        response = await client.patch(f"/api/v1/items/{item.id}", json=body, headers=auth_headers)

        assert response.status_code == 422
        assert response.json()["error_code"] == "VALIDATION_ERROR"

    async def test_patch_still_accepts_a_real_price(
        self, client: AsyncClient, auth_headers, test_user, db_session
    ):
        item = ClothingItem(
            user_id=test_user.id, type="shirt", image_path="x.jpg", status=ItemStatus.ready
        )
        db_session.add(item)
        await db_session.commit()

        response = await client.patch(
            f"/api/v1/items/{item.id}",
            json={"purchase_price": 99999999.99, "type": "pants"},
            headers=auth_headers,
        )

        assert response.status_code == 200
        assert response.json()["type"] == "pants"

    async def test_huge_page_number_is_refused(self, client: AsyncClient, auth_headers):
        response = await client.get(
            "/api/v1/items", params={"page": "100000000000000000000"}, headers=auth_headers
        )
        assert response.status_code == 422

    @pytest.mark.parametrize("path", ["/api/v1/items", "/api/v1/outfits"])
    async def test_search_with_a_nul_character_is_not_an_error(
        self, client: AsyncClient, auth_headers, path
    ):
        response = await client.get(path, params={"search": "\x00"}, headers=auth_headers)
        assert response.status_code == 200

    async def test_bulk_action_with_a_nul_in_its_search_filter_is_not_an_error(
        self, client: AsyncClient, auth_headers, test_user, db_session
    ):
        db_session.add(
            ClothingItem(user_id=test_user.id, type="shirt", image_path="x.jpg", name="keep")
        )
        await db_session.commit()

        response = await client.post(
            "/api/v1/items/bulk/delete",
            json={"select_all": True, "filters": {"search": "\u0000"}},
            headers=auth_headers,
        )

        assert response.status_code == 200

    async def test_ai_endpoint_test_rejects_a_non_string_url(
        self, client: AsyncClient, auth_headers
    ):
        response = await client.post(
            "/api/v1/users/me/preferences/test-ai-endpoint", json={"url": 5}, headers=auth_headers
        )
        assert response.status_code == 422

    async def test_ai_endpoint_test_still_requires_a_url(self, client: AsyncClient, auth_headers):
        response = await client.post(
            "/api/v1/users/me/preferences/test-ai-endpoint", json={}, headers=auth_headers
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "URL_REQUIRED"


class TestItemSearchIsLiteral:
    @pytest.mark.parametrize(("search", "expected"), [("%", {"100% cotton"}), ("_", {"my_tee"})])
    async def test_wildcards_match_only_themselves(
        self, client: AsyncClient, auth_headers, test_user, db_session, search, expected
    ):
        for name in ("100% cotton", "my_tee", "plain"):
            db_session.add(
                ClothingItem(
                    user_id=test_user.id,
                    type="shirt",
                    image_path=f"{name}.jpg",
                    name=name,
                    status=ItemStatus.ready,
                )
            )
        await db_session.commit()

        response = await client.get(
            "/api/v1/items", params={"search": search}, headers=auth_headers
        )

        assert response.status_code == 200
        assert {item["name"] for item in response.json()["items"]} == expected


class TestOutfitListFilters:
    @pytest.mark.parametrize("param", ["status", "source"])
    async def test_unknown_values_are_refused(self, client: AsyncClient, auth_headers, param):
        response = await client.get(
            "/api/v1/outfits", params={param: "bogus"}, headers=auth_headers
        )
        assert response.status_code == 422
        assert response.json()["error_code"] == "VALIDATION_ERROR"

    async def test_known_values_still_filter(
        self, client: AsyncClient, auth_headers, test_user, db_session
    ):
        db_session.add(
            Outfit(
                user_id=test_user.id,
                occasion="casual",
                scheduled_for=date.today(),
                status=OutfitStatus.pending,
                source=OutfitSource.scheduled,
            )
        )
        await db_session.commit()

        response = await client.get(
            "/api/v1/outfits",
            params={"status": "pending,accepted", "source": "scheduled"},
            headers=auth_headers,
        )

        assert response.status_code == 200
        assert response.json()["total"] == 1


class TestPreferenceValidation:
    async def test_excluding_an_item_that_is_not_yours_is_refused(
        self, client: AsyncClient, auth_headers
    ):
        response = await client.post(
            f"/api/v1/users/me/preferences/excluded-items/{uuid4()}", headers=auth_headers
        )
        assert response.status_code == 404
        assert response.json()["error_code"] == "ITEM_NOT_FOUND"

    @pytest.mark.parametrize("url", ["file:///etc/passwd", "gopher://x", "localhost:11434"])
    async def test_ai_endpoint_urls_must_be_http(self, client: AsyncClient, auth_headers, url):
        response = await client.patch(
            "/api/v1/users/me/preferences",
            json={"ai_endpoints": [{"name": "x", "url": url}]},
            headers=auth_headers,
        )
        assert response.status_code == 422

    async def test_an_http_ai_endpoint_is_saved(self, client: AsyncClient, auth_headers):
        response = await client.patch(
            "/api/v1/users/me/preferences",
            json={"ai_endpoints": [{"name": "x", "url": "https://ai.example/v1"}]},
            headers=auth_headers,
        )
        assert response.status_code == 200
        assert response.json()["ai_endpoints"][0]["url"] == "https://ai.example/v1"


def test_validate_image_accepts_up_to_the_upload_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_size_mb", 50)
    service = ImageService(str(tmp_path))
    photo = _image_bytes(1)
    padded = photo + b"\0" * (25 * 1024 * 1024)
    assert service.validate_image(padded, "image/jpeg")
    assert not service.validate_image(photo + b"\0" * (51 * 1024 * 1024), "image/jpeg")
