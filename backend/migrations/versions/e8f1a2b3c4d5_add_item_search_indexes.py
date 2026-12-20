"""index clothing items for wardrobe search (full-text and pg_trgm)

Revision ID: e8f1a2b3c4d5
Revises: a7d3c9e1f5b2
Create Date: 2026-12-20

"""

from collections.abc import Sequence

from alembic import op

revision: str = "e8f1a2b3c4d5"
down_revision: str | None = "a7d3c9e1f5b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Must stay identical to app.services.item_search.SEARCH_DOCUMENT_SQL, or the search stops using
# the index (it still works, just slower); test_item_search checks the two match. Copied rather
# than imported so that this migration keeps meaning what it meant when it ran.
SEARCH_DOCUMENT_SQL = (
    "setweight(to_tsvector('simple'::regconfig, coalesce(name, '')), 'A') || "
    "setweight(to_tsvector('simple'::regconfig, coalesce(brand, '')), 'B') || "
    "setweight(to_tsvector('simple'::regconfig, "
    "coalesce(subtype, '') || ' ' || coalesce(type, '')), 'C') || "
    "setweight(to_tsvector('simple'::regconfig, "
    "coalesce(notes, '') || ' ' || coalesce(ai_description, '')), 'D') || "
    "setweight(jsonb_to_tsvector('simple'::regconfig, coalesce(tags, '{}'::jsonb), "
    "'[\"string\"]'::jsonb), 'D')"
)


def upgrade() -> None:
    # pg_trgm is a trusted extension (Postgres 13+), so the database owner may create it.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_clothing_items_search "
        f"ON clothing_items USING gin (({SEARCH_DOCUMENT_SQL}))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_clothing_items_name_trgm "
        "ON clothing_items USING gin (name gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_clothing_items_brand_trgm "
        "ON clothing_items USING gin (brand gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_clothing_items_brand_trgm")
    op.execute("DROP INDEX IF EXISTS ix_clothing_items_name_trgm")
    op.execute("DROP INDEX IF EXISTS ix_clothing_items_search")
    # The extension stays: it may have been installed before this migration, and dropping it
    # would need superuser rights on some hosts. The older code does not use it.
