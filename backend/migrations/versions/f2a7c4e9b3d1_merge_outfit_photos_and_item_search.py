"""merge the outfit-photo and item-search heads

Upstream added outfits.photo (b5e2f8a4c1d7) while this fork added the wardrobe search indexes
(e8f1a2b3c4d5), both after earlier revisions on separate lines. Merging instead of re-parenting
keeps databases that already ran either line valid: they apply only the other one.

Revision ID: f2a7c4e9b3d1
Revises: b5e2f8a4c1d7, e8f1a2b3c4d5
Create Date: 2026-12-26 00:00:00.000000
"""

from collections.abc import Sequence

revision: str = "f2a7c4e9b3d1"
down_revision: tuple[str, str] = ("b5e2f8a4c1d7", "e8f1a2b3c4d5")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
