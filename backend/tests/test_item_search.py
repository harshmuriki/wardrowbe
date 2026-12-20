"""Wardrobe search against Postgres: facets, full text, ranking, the relaxed fallback,
list/bulk parity, autocomplete and the search index migration."""

import importlib.util
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem, ItemStatus
from app.schemas.item import ItemFilter, ItemFilterFields
from app.services.item_search import SEARCH_DOCUMENT_SQL
from app.services.item_service import ItemService
from tests.migration_helpers import alembic

SEARCH_MIGRATION = "e8f1a2b3c4d5"
BEFORE_SEARCH_MIGRATION = "a7d3c9e1f5b2"

WARDROBE = {
    "black-linen-shirt": {
        "type": "shirt",
        "name": "Summer shirt",
        "colors": ["black"],
        "primary_color": "black",
        "material": "linen",
        "season": ["summer"],
    },
    "navy-oxford": {
        "type": "shirt",
        "subtype": "oxford",
        "name": "Blue Oxford",
        "brand": "Brooks Brothers",
        "colors": ["navy", "white"],
        "primary_color": "navy",
        "material": "cotton",
        "formality": "business-casual",
    },
    "white-tee-black-print": {
        "type": "t-shirt",
        "name": "Band tee",
        "colors": ["white", "black"],
        "primary_color": "white",
        "pattern": "graphic",
        "notes": "vintage tour print",
    },
    "black-jeans": {
        "type": "jeans",
        "brand": "Levi's",
        "colors": ["black"],
        "primary_color": "black",
        "material": "denim",
        "tags": {"fit": "slim"},
        "favorite": True,
    },
    "blue-jeans": {
        "type": "jeans",
        "brand": "Patagonia",
        "colors": ["blue"],
        "primary_color": "blue",
        "material": "denim",
        "needs_wash": True,
        "wear_count": 3,
    },
    "red-dress": {
        "type": "dress",
        "subtype": "midi",
        "name": "Red midi",
        "colors": ["red"],
        "primary_color": "red",
        "pattern": "floral",
        "season": ["all-season"],
        "last_worn_at": date.today() - timedelta(days=3),
        "wear_count": 1,
    },
    "grey-cardigan": {
        "type": "cardigan",
        "brand": "Jens Outfitters",
        "colors": ["gray"],
        "primary_color": "gray",
        "material": "wool",
        "season": ["winter", "fall"],
    },
}


async def _seed(db_session: AsyncSession, user_id) -> dict:
    items = {}
    for key, fields in WARDROBE.items():
        items[key] = ClothingItem(
            user_id=user_id,
            image_path=f"test/{uuid4()}.jpg",
            status=ItemStatus.ready,
            tags=fields.get("tags", {}),
            **{k: v for k, v in fields.items() if k != "tags"},
        )
    db_session.add_all(items.values())
    await db_session.commit()
    return {item.id: key for key, item in items.items()}


async def _search(service: ItemService, user_id, query: str, **filters):
    items, total, interpreted = await service.get_list(
        user_id, ItemFilter(search=query, **filters), page_size=100
    )
    return items, total, interpreted


def _keys(items, keys_by_id) -> list[str]:
    return [keys_by_id[item.id] for item in items]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        # Facets: OR within one, AND across.
        ("black shirt", {"black-linen-shirt"}),
        ("black or navy shirt", {"black-linen-shirt", "navy-oxford"}),
        ("linen", {"black-linen-shirt"}),
        ("jeans", {"black-jeans", "blue-jeans"}),
        ("slim jeans", {"black-jeans"}),
        ("oxford", {"navy-oxford"}),
        ("grey", {"grey-cardigan"}),
        # All-season items are summer items too.
        ("summer", {"black-linen-shirt", "red-dress"}),
        ("office", {"navy-oxford"}),
        # Exclusions.
        ("jeans -black", {"blue-jeans"}),
        ("shirt not navy", {"black-linen-shirt"}),
        ("-denim -shirt -cardigan", {"white-tee-black-print", "red-dress"}),
        # Keywords.
        ("favourite", {"black-jeans"}),
        ("dirty jeans", {"blue-jeans"}),
        ("never worn jeans", {"black-jeans"}),
        ("worn recently", {"red-dress"}),
        ("-favorite jeans", {"blue-jeans"}),
        # Free text: brand, notes, prefix and trigram typo.
        ("patagonia", {"blue-jeans"}),
        ("patag", {"blue-jeans"}),
        ("patagnoia", {"blue-jeans"}),
        ("levi", {"black-jeans"}),
        ("tour", {"white-tee-black-print"}),
        ('"blue oxford"', {"navy-oxford"}),
        ("brooks oxford", {"navy-oxford"}),
        # Typos in vocabulary, and a brand that looks like one.
        ("cardigam", {"grey-cardigan"}),
        ("jens", {"grey-cardigan"}),
        # Characters LIKE and tsquery treat specially are just text.
        ("100%", set()),
        ('"a_b"', set()),
        ("o'neill & co | !", set()),
    ],
)
async def test_search_matches(db_session: AsyncSession, test_user, query, expected):
    keys_by_id = await _seed(db_session, test_user.id)
    items, total, interpreted = await _search(ItemService(db_session), test_user.id, query)
    found = set(_keys(items, keys_by_id))
    if interpreted["relaxed"]:
        found = set()
    assert found == expected
    assert total == len(items) or interpreted["relaxed"]


async def test_brand_in_wardrobe_is_not_corrected(db_session: AsyncSession, test_user):
    await _seed(db_session, test_user.id)
    _, _, interpreted = await _search(ItemService(db_session), test_user.id, "jens")
    assert interpreted["corrections"] == []
    assert [t["value"] for t in interpreted["text"]] == ["jens"]


async def test_correction_is_reported(db_session: AsyncSession, test_user):
    await _seed(db_session, test_user.id)
    _, _, interpreted = await _search(ItemService(db_session), test_user.id, "cardigam")
    assert interpreted["corrections"] == [
        {"from": "cardigam", "to": "cardigan", "facet": "type", "start": 0, "end": 8}
    ]


async def test_relevance_ranks_primary_colour_and_name_matches_first(
    db_session: AsyncSession, test_user
):
    keys_by_id = await _seed(db_session, test_user.id)
    service = ItemService(db_session)

    items, _, _ = await _search(service, test_user.id, "black")
    keys = _keys(items, keys_by_id)
    # The tee is only partly black, so it comes after the items whose main colour is black.
    assert set(keys) == {"black-linen-shirt", "white-tee-black-print", "black-jeans"}
    assert keys[-1] == "white-tee-black-print"

    # A name match outranks a notes match.
    db_session.add(
        ClothingItem(
            user_id=test_user.id,
            image_path="test/x.jpg",
            type="hat",
            notes="goes with my summer shirt",
            status=ItemStatus.ready,
        )
    )
    await db_session.commit()
    items, _, _ = await _search(service, test_user.id, "summer shirt")
    assert _keys(items, {**keys_by_id})[0] == "black-linen-shirt"


async def test_explicit_sort_still_applies(db_session: AsyncSession, test_user):
    keys_by_id = await _seed(db_session, test_user.id)
    items, _, _ = await _search(
        ItemService(db_session), test_user.id, "jeans", sort_by="wear_count", sort_order="desc"
    )
    assert _keys(items, keys_by_id) == ["blue-jeans", "black-jeans"]


async def test_relaxed_fallback_when_nothing_matches_every_condition(
    db_session: AsyncSession, test_user
):
    keys_by_id = await _seed(db_session, test_user.id)
    service = ItemService(db_session)

    # Nothing is red and linen, but both exist.
    items, total, interpreted = await _search(service, test_user.id, "red linen")
    assert interpreted["relaxed"] is True
    assert set(_keys(items, keys_by_id)) == {"red-dress", "black-linen-shirt"}
    assert total == 2

    # The best partial match comes first: a red linen-free dress ranks with a linen shirt by
    # facet weight; adding "dress" makes the dress match two of three conditions.
    items, _, interpreted = await _search(service, test_user.id, "red linen dress")
    assert interpreted["relaxed"] is True
    assert _keys(items, keys_by_id)[0] == "red-dress"

    # Exclusions and keywords are never relaxed away.
    items, _, interpreted = await _search(service, test_user.id, "red linen -floral")
    assert interpreted["relaxed"] is True
    assert _keys(items, keys_by_id) == ["black-linen-shirt"]

    # A single condition has nothing to relax.
    items, total, interpreted = await _search(service, test_user.id, "purple")
    assert (items, total, interpreted["relaxed"]) == ([], 0, False)

    # A strict match is never relaxed.
    _, _, interpreted = await _search(service, test_user.id, "black jeans")
    assert interpreted["relaxed"] is False


@pytest.fixture
def fake_redis():
    with patch("app.api.items.create_pool", new_callable=AsyncMock) as mock_create_pool:
        redis = AsyncMock()
        redis.enqueue_job.return_value.job_id = "job-id"
        mock_create_pool.return_value = redis
        yield redis


PARITY_QUERIES = [
    "black",
    "black or navy shirt",
    "jeans -black",
    "favourite",
    "patagnoia",
    "cardigam",
    '"blue oxford"',
    "summer -dress",
    "red linen",  # relaxed in the list: bulk must act on nothing
]


@pytest.mark.parametrize("query", PARITY_QUERIES)
async def test_bulk_ids_match_the_strict_list(db_session: AsyncSession, test_user, query):
    await _seed(db_session, test_user.id)
    service = ItemService(db_session)
    items, _, interpreted = await _search(service, test_user.id, query)
    listed = set() if interpreted["relaxed"] else {item.id for item in items}
    bulk = set(await service.get_ids_by_filter(test_user.id, ItemFilterFields(search=query)))
    assert bulk == listed


@pytest.mark.parametrize("query", ["jeans -black", "black or navy shirt", "red linen"])
async def test_bulk_delete_through_the_api_hits_what_the_list_shows(
    client: AsyncClient, db_session: AsyncSession, test_user, auth_headers, fake_redis, query
):
    user_id = test_user.id
    await _seed(db_session, user_id)
    listed = await client.get(
        "/api/v1/items", params={"search": query, "page_size": 100}, headers=auth_headers
    )
    assert listed.status_code == 200
    body = listed.json()
    shown = set() if body["interpreted"]["relaxed"] else {i["id"] for i in body["items"]}

    response = await client.post(
        "/api/v1/items/bulk/delete",
        json={"select_all": True, "filters": {"search": query, "is_archived": False}},
        headers=auth_headers,
    )
    assert response.status_code == 200
    db_session.expire_all()
    remaining = {
        str(i)
        for i in await db_session.scalars(
            select(ClothingItem.id).where(ClothingItem.user_id == user_id)
        )
    }
    deleted = {i["id"] for i in body["items"]} - remaining
    assert deleted == shown
    assert response.json()["deleted"] == len(shown)


async def test_list_endpoint_reports_the_interpretation(
    client: AsyncClient, db_session: AsyncSession, test_user, auth_headers
):
    await _seed(db_session, test_user.id)
    response = await client.get(
        "/api/v1/items",
        params={"search": 'black or navy -linen "oxford" favourite jens brooks'},
        headers=auth_headers,
    )
    assert response.status_code == 200
    interpreted = response.json()["interpreted"]
    assert [(f["facet"], f["value"]) for f in interpreted["facets"]] == [
        ("color", "black"),
        ("color", "navy"),
    ]
    assert [(e["facet"], e["value"]) for e in interpreted["excluded"]] == [("material", "linen")]
    assert [p["value"] for p in interpreted["phrases"]] == ["oxford"]
    assert [k["keyword"] for k in interpreted["keywords"]] == ["favorite"]
    assert [t["value"] for t in interpreted["text"]] == ["jens", "brooks"]
    assert interpreted["relaxed"] in (True, False)

    plain = await client.get("/api/v1/items", headers=auth_headers)
    assert plain.json()["interpreted"] is None


async def test_localized_search_uses_the_profile_language(
    client: AsyncClient, db_session: AsyncSession, test_user, auth_headers
):
    keys_by_id = await _seed(db_session, test_user.id)
    test_user.locale = "de"
    await db_session.commit()
    response = await client.get(
        "/api/v1/items", params={"search": "schwarz hemd"}, headers=auth_headers
    )
    ids = {i["id"] for i in response.json()["items"]}
    assert {keys_by_id[UUID(i)] for i in ids} == {"black-linen-shirt"}


async def test_suggest(client: AsyncClient, db_session: AsyncSession, test_user, auth_headers):
    await _seed(db_session, test_user.id)

    async def suggest(q: str) -> list[tuple[str, str]]:
        response = await client.get(
            "/api/v1/items/search/suggest", params={"q": q}, headers=auth_headers
        )
        assert response.status_code == 200
        return [(s["kind"], s["value"]) for s in response.json()["suggestions"]]

    # Black is on three items, blue on one; purple is in the vocabulary but not the wardrobe.
    assert (await suggest("bl"))[:2] == [("color", "black"), ("color", "blue")]
    assert ("brand", "Brooks Brothers") in await suggest("bro")
    assert ("name", "Blue Oxford") in await suggest("blue ox")
    assert await suggest("purp") == []
    assert await suggest("") == []
    assert await suggest("black ") == []
    assert ("type", "jeans") in await suggest("navy -je")

    response = await client.get(
        "/api/v1/items/search/suggest", params={"q": "navy -je"}, headers=auth_headers
    )
    jeans = next(s for s in response.json()["suggestions"] if s["value"] == "jeans")
    assert (jeans["insert"], jeans["replace_from"]) == ("-jeans", 5)
    response = await client.get(
        "/api/v1/items/search/suggest", params={"q": "blue ox"}, headers=auth_headers
    )
    name = next(s for s in response.json()["suggestions"] if s["kind"] == "name")
    assert (name["insert"], name["replace_from"]) == ('"Blue Oxford"', 0)


async def test_suggest_is_scoped_to_the_user(
    client: AsyncClient, db_session: AsyncSession, test_user, auth_headers
):
    from app.models import User

    other = User(
        external_id=f"other-{uuid4()}",
        email=f"other-{uuid4()}@example.com",
        display_name="Other",
    )
    db_session.add(other)
    await db_session.flush()
    db_session.add(
        ClothingItem(
            user_id=other.id,
            image_path="test/o.jpg",
            type="poncho",
            brand="Secret Brand",
            status=ItemStatus.ready,
        )
    )
    await db_session.commit()
    response = await client.get(
        "/api/v1/items/search/suggest", params={"q": "sec"}, headers=auth_headers
    )
    assert response.json()["suggestions"] == []
    listed = await client.get("/api/v1/items", params={"search": "poncho"}, headers=auth_headers)
    assert listed.json()["total"] == 0


def _migration_document_sql() -> str:
    path = next(
        Path(__file__)
        .parent.parent.joinpath("migrations", "versions")
        .glob(f"{SEARCH_MIGRATION}_*.py")
    )
    spec = importlib.util.spec_from_file_location("search_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SEARCH_DOCUMENT_SQL


def test_migration_indexes_the_expression_the_search_uses():
    assert _migration_document_sql() == SEARCH_DOCUMENT_SQL


async def test_full_text_search_can_use_the_index(db_session: AsyncSession, test_user):
    await db_session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = (
        await db_session.execute(
            text(
                "EXPLAIN SELECT id FROM clothing_items "
                f"WHERE ({SEARCH_DOCUMENT_SQL}) @@ to_tsquery('simple', 'shirt:*')"
            )
        )
    ).scalars()
    assert "ix_clothing_items_search" in "\n".join(plan)
    await db_session.rollback()


async def _indexes(db_session: AsyncSession) -> set[str]:
    rows = await db_session.execute(
        text("SELECT indexname FROM pg_indexes WHERE tablename = 'clothing_items'")
    )
    return set(rows.scalars())


SEARCH_INDEXES = {
    "ix_clothing_items_search",
    "ix_clothing_items_name_trgm",
    "ix_clothing_items_brand_trgm",
}


async def test_migration_downgrades_and_upgrades(db_session: AsyncSession, test_user):
    user_id = test_user.id
    await _seed(db_session, user_id)
    assert SEARCH_INDEXES <= await _indexes(db_session)
    await db_session.commit()
    alembic("downgrade", BEFORE_SEARCH_MIGRATION)
    try:
        assert not SEARCH_INDEXES & await _indexes(db_session)
        await db_session.rollback()
    finally:
        alembic("upgrade", "head")
    assert SEARCH_INDEXES <= await _indexes(db_session)
    # Upgrading over existing rows works, and twice is harmless.
    alembic("upgrade", "head")
    items, _, _ = await _search(ItemService(db_session), user_id, "linen")
    assert len(items) == 1
