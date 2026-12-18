"""Track image objects to delete after committing the change to their owner.

Revision ID: 5339fafebca0
Revises: a7d3c9e1f5b2
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5339fafebca0"
down_revision: str | None = "a7d3c9e1f5b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the durable image-deletion queue and its retry index."""
    op.create_table(
        "image_deletions",
        sa.Column("key", sa.String(500), primary_key=True),
        sa.Column(
            "retry_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_image_deletions_retry_at", "image_deletions", ["retry_at"])


def downgrade() -> None:
    """Remove the image-deletion queue."""
    op.drop_table("image_deletions")
