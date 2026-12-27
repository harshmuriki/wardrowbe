#!/usr/bin/env python3
"""
Seed a demo user with a wardrobe, outfit history and feedback, for local UI work.

Usage (local dev stack only; see scripts/dev.sh and docker-compose.local.yml):
    scripts/dev.sh seed
    docker compose -p wardrowbe-dev exec backend python scripts/seed_demo.py

Sign in at /login with the dev login using DEMO_EMAIL below. Re-running wipes the demo user
(database rows cascade; stored images are removed) and seeds again, so the data is always the
same shape. The script refuses to run unless the backend is in dev mode, so it can never touch a
production database.
"""

import asyncio
import json
import random
import re
import shutil
import sys
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from PIL import Image, ImageDraw
from sqlalchemy import delete, select

from app.config import get_settings
from app.database import async_session_maker
from app.models.item import ClothingItem, ItemHistory, ItemStatus, TaggedBy, TaggingStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.preference import UserPreference
from app.models.user import User
from app.services.image_service import ImageService

DEMO_EMAIL = "demo@wardrowbe.local"
DEMO_NAME = "Demo User"
# The dev login (frontend/lib/auth.ts) uses the email, slugged, as the external id.
DEMO_EXTERNAL_ID = re.sub(r"[^a-z0-9]", "-", DEMO_EMAIL.lower())

COLOR_HEX = {
    "black": "#1a1a1a",
    "white": "#FAFAFA",
    "gray": "#808080",
    "navy": "#1B2A4A",
    "blue": "#4A7DB8",
    "light-blue": "#9CBFE0",
    "burgundy": "#722F37",
    "green": "#4A7C59",
    "olive": "#707B52",
    "brown": "#8B5A3C",
    "tan": "#C9B896",
    "beige": "#D4C4A8",
    "cream": "#F5F5DC",
    "red": "#C44536",
    "yellow": "#D4A84B",
}

# (type, subtype, name, primary colour, extra colours, pattern, material, formality, styles,
#  seasons, favorite)
ITEMS = [
    (
        "t-shirt",
        None,
        "White tee",
        "white",
        [],
        "solid",
        "cotton",
        "casual",
        ["casual", "minimalist"],
        ["all-season"],
        True,
    ),
    (
        "t-shirt",
        None,
        "Black tee",
        "black",
        [],
        "solid",
        "cotton",
        "casual",
        ["casual", "minimalist"],
        ["all-season"],
        False,
    ),
    (
        "t-shirt",
        None,
        "Striped tee",
        "navy",
        ["white"],
        "striped",
        "cotton",
        "casual",
        ["casual", "preppy"],
        ["spring", "summer"],
        False,
    ),
    (
        "shirt",
        "oxford",
        "Blue oxford",
        "light-blue",
        [],
        "solid",
        "cotton",
        "smart-casual",
        ["classic", "preppy"],
        ["all-season"],
        True,
    ),
    (
        "shirt",
        "flannel",
        "Red flannel",
        "red",
        ["black"],
        "plaid",
        "cotton",
        "casual",
        ["rugged", "casual"],
        ["fall", "winter"],
        False,
    ),
    (
        "shirt",
        "button-down",
        "White button-down",
        "white",
        [],
        "solid",
        "cotton",
        "business-casual",
        ["classic", "elegant"],
        ["all-season"],
        False,
    ),
    (
        "polo",
        None,
        "Olive polo",
        "olive",
        [],
        "solid",
        "cotton",
        "smart-casual",
        ["preppy"],
        ["spring", "summer"],
        False,
    ),
    (
        "sweater",
        "crewneck",
        "Cream crewneck",
        "cream",
        [],
        "solid",
        "wool",
        "smart-casual",
        ["classic", "minimalist"],
        ["fall", "winter"],
        True,
    ),
    (
        "sweater",
        "turtleneck",
        "Black turtleneck",
        "black",
        [],
        "solid",
        "knit",
        "smart-casual",
        ["minimalist", "elegant"],
        ["fall", "winter"],
        False,
    ),
    (
        "hoodie",
        None,
        "Gray hoodie",
        "gray",
        [],
        "solid",
        "fleece",
        "very-casual",
        ["streetwear", "sporty"],
        ["fall", "winter", "spring"],
        False,
    ),
    (
        "jeans",
        None,
        "Indigo jeans",
        "blue",
        [],
        "solid",
        "denim",
        "casual",
        ["casual", "classic"],
        ["all-season"],
        True,
    ),
    (
        "jeans",
        None,
        "Black jeans",
        "black",
        [],
        "solid",
        "denim",
        "casual",
        ["streetwear", "modern"],
        ["all-season"],
        False,
    ),
    (
        "pants",
        "chinos",
        "Tan chinos",
        "tan",
        [],
        "solid",
        "cotton",
        "smart-casual",
        ["classic", "preppy"],
        ["spring", "summer", "fall"],
        False,
    ),
    (
        "pants",
        "trousers",
        "Navy trousers",
        "navy",
        [],
        "solid",
        "wool",
        "business-casual",
        ["classic", "elegant"],
        ["all-season"],
        False,
    ),
    (
        "shorts",
        None,
        "Khaki shorts",
        "beige",
        [],
        "solid",
        "cotton",
        "casual",
        ["casual"],
        ["summer"],
        False,
    ),
    (
        "jacket",
        "denim-jacket",
        "Denim jacket",
        "blue",
        [],
        "solid",
        "denim",
        "casual",
        ["casual", "vintage"],
        ["spring", "fall"],
        False,
    ),
    (
        "jacket",
        "bomber",
        "Olive bomber",
        "olive",
        [],
        "solid",
        "nylon",
        "casual",
        ["streetwear"],
        ["spring", "fall"],
        False,
    ),
    (
        "coat",
        None,
        "Camel coat",
        "brown",
        [],
        "solid",
        "wool",
        "formal",
        ["classic", "elegant"],
        ["winter"],
        True,
    ),
    (
        "blazer",
        None,
        "Navy blazer",
        "navy",
        [],
        "solid",
        "wool",
        "business-casual",
        ["classic"],
        ["all-season"],
        False,
    ),
    (
        "sneakers",
        "low-top",
        "White sneakers",
        "white",
        [],
        "solid",
        "leather",
        "casual",
        ["minimalist", "casual"],
        ["all-season"],
        True,
    ),
    (
        "sneakers",
        "chunky",
        "Gray runners",
        "gray",
        ["white"],
        "solid",
        "nylon",
        "very-casual",
        ["sporty", "athletic"],
        ["all-season"],
        False,
    ),
    (
        "boots",
        "chelsea",
        "Brown chelsea boots",
        "brown",
        [],
        "solid",
        "suede",
        "smart-casual",
        ["classic", "rugged"],
        ["fall", "winter"],
        False,
    ),
    (
        "shoes",
        "loafers",
        "Black loafers",
        "black",
        [],
        "solid",
        "leather",
        "business-casual",
        ["classic", "elegant"],
        ["all-season"],
        False,
    ),
    (
        "scarf",
        None,
        "Burgundy scarf",
        "burgundy",
        [],
        "solid",
        "wool",
        "casual",
        ["classic"],
        ["winter"],
        False,
    ),
]

TOPS = {"t-shirt", "shirt", "polo", "sweater", "hoodie", "sweatshirt", "top", "blouse"}
BOTTOMS = {"jeans", "pants", "shorts", "skirt"}
OUTER = {"jacket", "coat", "blazer", "cardigan"}
FEET = {"sneakers", "boots", "shoes"}
OCCASIONS = ["casual", "office", "weekend", "date", "dinner", "brunch", "travel"]
# Outfits created per week, oldest first; the last entry is the current week.
WEEKLY_OUTFITS = [2, 4, 3, 5, 4, 6, 3, 7]


def _shape(kind: str) -> list[tuple[int, int]]:
    """A flat silhouette per garment family on a 600x600 canvas."""
    if kind in TOPS:
        return [
            (170, 120),
            (250, 100),
            (300, 130),
            (350, 100),
            (430, 120),
            (530, 230),
            (460, 290),
            (430, 260),
            (430, 500),
            (170, 500),
            (170, 260),
            (140, 290),
            (70, 230),
        ]
    if kind in BOTTOMS:
        hem = 340 if kind == "shorts" else 520
        return [(200, 90), (400, 90), (430, hem), (330, hem), (300, 230), (270, hem), (170, hem)]
    if kind in OUTER:
        return [
            (160, 100),
            (250, 90),
            (300, 200),
            (350, 90),
            (440, 100),
            (550, 260),
            (480, 320),
            (450, 290),
            (450, 530),
            (150, 530),
            (150, 290),
            (120, 320),
            (50, 260),
        ]
    if kind in FEET:
        return [(110, 330), (300, 300), (420, 360), (500, 380), (510, 440), (100, 440)]
    return [(180, 150), (420, 150), (440, 450), (160, 450)]  # scarf and the like


# Optional copy of real wardrobe items (items.json + images/), made by hand from another install
# and gitignored. When present they replace the generated clothes; generated items of other
# kinds (shoes, say) stay so outfits stay complete.
IMPORT_DIR = Path(__file__).parent.parent / ".dev-import"
IMPORT_FIELDS = (
    "type", "subtype", "name", "brand", "colors", "primary_color", "pattern", "material",
    "style", "formality", "season", "tags", "favorite", "ai_description", "wash_interval",
)  # fmt: skip


def _load_imported() -> list[dict]:
    manifest = IMPORT_DIR / "items.json"
    if not manifest.exists():
        return []
    rows = json.loads(manifest.read_text())
    return [r for r in rows if (IMPORT_DIR / "images" / Path(r["image"]).name).exists()]


def _family(kind: str) -> str:
    for name, kinds in (("top", TOPS), ("bottom", BOTTOMS), ("outer", OUTER), ("feet", FEET)):
        if kind in kinds:
            return name
    return kind


def _garment_png(kind: str, color: str, accent: str | None, pattern: str) -> bytes:
    fill = COLOR_HEX[color]
    img = Image.new("RGB", (600, 600), "#F3F1EA")
    draw = ImageDraw.Draw(img)
    shape = _shape(kind)
    outline = "#2a2a2a" if color in {"white", "cream", "beige"} else None
    draw.polygon(shape, fill=fill, outline=outline, width=3)
    if accent and pattern in {"striped", "plaid"}:
        mask = Image.new("L", img.size, 0)
        ImageDraw.Draw(mask).polygon(shape, fill=255)
        stripes = Image.new("RGB", img.size, fill)
        sd = ImageDraw.Draw(stripes)
        for y in range(0, 600, 36):
            sd.rectangle([0, y, 600, y + 12], fill=COLOR_HEX[accent])
        if pattern == "plaid":
            for x in range(0, 600, 48):
                sd.rectangle([x, 0, x + 10, 600], fill=COLOR_HEX[accent])
        img.paste(stripes, (0, 0), mask)
    out = BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


async def seed() -> None:
    settings = get_settings()
    if not settings.dev_mode:
        sys.exit(
            "Refusing to seed: the backend is not in dev mode (DEBUG=true, no OIDC/forward-auth)."
        )

    rng = random.Random(42)
    images = ImageService()
    today = date.today()
    now = datetime.now(UTC)

    async with async_session_maker() as db:
        old = (
            await db.execute(select(User.id).where(User.email == DEMO_EMAIL))
        ).scalar_one_or_none()
        if old:
            await db.execute(delete(User).where(User.id == old))
            await db.commit()
            shutil.rmtree(Path(settings.storage_path) / str(old), ignore_errors=True)

        user = User(
            external_id=DEMO_EXTERNAL_ID,
            email=DEMO_EMAIL,
            email_verified=True,
            display_name=DEMO_NAME,
            role="admin",
            timezone="UTC",
            locale="en",
            location_lat=37.7749,
            location_lon=-122.4194,
            location_name="San Francisco",
            onboarding_completed=True,
            last_login_at=now,
        )
        db.add(user)
        await db.flush()
        db.add(
            UserPreference(
                user_id=user.id,
                temperature_unit="celsius",
                color_favorites=["navy", "cream"],
                color_avoid=["yellow"],
            )
        )

        imported = _load_imported()
        covered = {_family(r["type"]) for r in imported}
        items: list[ClothingItem] = []
        for i, row in enumerate(imported):
            data = (IMPORT_DIR / "images" / Path(row["image"]).name).read_bytes()
            paths = await images.process_and_store(user.id, data, Path(row["image"]).name)
            item = ClothingItem(
                user_id=user.id,
                **{f: row[f] for f in IMPORT_FIELDS if row.get(f) is not None},
                image_path=paths["image_path"],
                medium_path=paths.get("medium_path"),
                thumbnail_path=paths.get("thumbnail_path"),
                image_hash=paths.get("image_hash"),
                status=ItemStatus.ready,
                tagging_status=TaggingStatus.tagged,
                tagged_by=TaggedBy.manual,
                tagged_at=now,
                ai_processed=False,
                created_at=now - timedelta(days=90 - i),
            )
            db.add(item)
            items.append(item)

        for i, (
            kind,
            sub,
            name,
            color,
            extra,
            pattern,
            material,
            formality,
            styles,
            seasons,
            fav,
        ) in enumerate(ITEMS):
            if _family(kind) in covered:
                continue
            png = _garment_png(kind, color, extra[0] if extra else None, pattern)
            paths = await images.process_and_store(user.id, png, f"{kind}.png")
            item = ClothingItem(
                user_id=user.id,
                type=kind,
                subtype=sub,
                name=name,
                image_path=paths["image_path"],
                medium_path=paths.get("medium_path"),
                thumbnail_path=paths.get("thumbnail_path"),
                image_hash=paths.get("image_hash"),
                colors=[color, *extra],
                primary_color=color,
                pattern=pattern,
                material=material,
                formality=formality,
                style=styles,
                season=seasons,
                favorite=fav,
                status=ItemStatus.ready,
                tagging_status=TaggingStatus.tagged,
                tagged_by=TaggedBy.manual,
                tagged_at=now,
                ai_processed=False,
                created_at=now - timedelta(days=70 - i),
            )
            db.add(item)
            items.append(item)
        await db.flush()

        by_kind = lambda kinds: [it for it in items if it.type in kinds]  # noqa: E731
        tops, bottoms, outer, feet = by_kind(TOPS), by_kind(BOTTOMS), by_kind(OUTER), by_kind(FEET)

        def pick() -> list[ClothingItem]:
            chosen = [rng.choice(tops), rng.choice(bottoms), rng.choice(feet)]
            if rng.random() < 0.5:
                chosen.insert(1, rng.choice(outer))
            return chosen

        weeks = len(WEEKLY_OUTFITS)
        for w, count in enumerate(WEEKLY_OUTFITS):
            week_start = now - timedelta(days=7 * (weeks - w))
            for n in range(count):
                created = week_start + timedelta(days=rng.uniform(0.2, 6.8))
                created = min(created, now - timedelta(hours=2 + n))
                # Mostly accepted, some rejected, a few never answered.
                roll = rng.random()
                status = (
                    OutfitStatus.accepted
                    if roll < 0.7
                    else OutfitStatus.rejected
                    if roll < 0.88
                    else OutfitStatus.viewed
                )
                occasion = rng.choice(OCCASIONS)
                outfit = Outfit(
                    user_id=user.id,
                    occasion=occasion,
                    status=status,
                    source=rng.choice([OutfitSource.on_demand, OutfitSource.scheduled]),
                    scheduled_for=created.date(),
                    created_at=created,
                    sent_at=created,
                    viewed_at=created + timedelta(minutes=5),
                    responded_at=None
                    if status == OutfitStatus.viewed
                    else created + timedelta(minutes=9),
                    weather_data={
                        "temperature": rng.randint(8, 22),
                        "condition": rng.choice(["sunny", "cloudy", "rain"]),
                    },
                    reasoning="Balanced layers for the forecast, anchored on a neutral base.",
                )
                db.add(outfit)
                await db.flush()
                chosen = pick()
                for pos, it in enumerate(chosen):
                    db.add(OutfitItem(outfit_id=outfit.id, item_id=it.id, position=pos))
                    it.suggestion_count += 1
                if status == OutfitStatus.accepted:
                    worn = created.date()
                    db.add(
                        UserFeedback(
                            outfit_id=outfit.id,
                            accepted=True,
                            rating=rng.choice([3, 4, 4, 5, 5]),
                            worn_at=worn,
                            actually_worn=True,
                        )
                    )
                    for it in chosen:
                        it.acceptance_count += 1
                        it.wear_count += 1
                        it.wears_since_wash += 1
                        it.last_worn_at = max(it.last_worn_at or worn, worn)
                        db.add(
                            ItemHistory(
                                item_id=it.id, outfit_id=outfit.id, worn_at=worn, occasion=occasion
                            )
                        )
                elif status == OutfitStatus.rejected:
                    db.add(UserFeedback(outfit_id=outfit.id, accepted=False))

        # Two suggestions waiting on the dashboard today.
        for occasion in ("office", "casual"):
            outfit = Outfit(
                user_id=user.id,
                occasion=occasion,
                status=OutfitStatus.sent,
                source=OutfitSource.scheduled,
                scheduled_for=today,
                created_at=now,
                sent_at=now,
                weather_data={"temperature": 14, "condition": "cloudy"},
                reasoning="A light layer over a crisp base for a cool, cloudy day.",
            )
            db.add(outfit)
            await db.flush()
            for pos, it in enumerate(pick()):
                db.add(OutfitItem(outfit_id=outfit.id, item_id=it.id, position=pos))

        for it in items:
            it.last_suggested_at = today
            if it.wears_since_wash >= 4:
                it.needs_wash = True

        await db.commit()
        total = sum(WEEKLY_OUTFITS) + 2
        print(
            f"Seeded {DEMO_EMAIL}: {len(items)} items ({len(imported)} imported), "
            f"{total} outfits over {weeks} weeks."
        )


if __name__ == "__main__":
    asyncio.run(seed())
