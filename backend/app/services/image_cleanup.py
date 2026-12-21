import asyncio
import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ImageDeletion
from app.services.image_service import VARIANTS, ImageService

logger = logging.getLogger(__name__)

IMAGE_FIELDS = frozenset(variant.path_field for variant in VARIANTS) | {"original_image_path"}


def image_keys(paths: Mapping[str, str | None]) -> set[str]:
    """Collect the storage keys from a set of photo fields."""
    return {path for field, path in paths.items() if field in IMAGE_FIELDS and path}


def superseded_image_keys(old: Mapping[str, str | None], new: Mapping[str, str | None]) -> set[str]:
    """Collect old objects from columns `new` rewrites that `new` no longer names.

    Columns `new` leaves out (a rotate keeps the backup) are untouched. The
    resulting keys are committed with `new`, then deleted after the commit, so
    a failed commit never leaves a row pointing at a deleted object.
    """
    replaced = image_keys({field: old.get(field) for field in new})
    return replaced - image_keys(new)


async def commit_image_changes(db: AsyncSession, removed_keys: set[str]) -> None:
    """Record deletes in the transaction that removes the image references."""
    if removed_keys:
        await db.execute(
            insert(ImageDeletion)
            .values([{"key": key} for key in sorted(removed_keys)])
            .on_conflict_do_nothing(index_elements=[ImageDeletion.key])
        )
    await db.commit()
    if removed_keys:
        # Try immediately so old signed URLs stop serving the deleted photo. The
        # image worker can pick up the committed records if this attempt fails.
        try:
            async with AsyncSession(bind=db.bind) as cleanup_db:
                await delete_pending_images(cleanup_db, removed_keys)
        except Exception:
            logger.exception("Could not run immediate image cleanup")


async def delete_pending_images(db: AsyncSession, keys: set[str] | None = None) -> None:
    """Delete due objects, preserving failed attempts for the next retry."""
    pending = select(ImageDeletion).where(ImageDeletion.retry_at <= func.now())
    if keys is None:
        pending = pending.order_by(ImageDeletion.retry_at, ImageDeletion.key).limit(100)
    else:
        pending = pending.where(ImageDeletion.key.in_(keys))
    rows = (await db.scalars(pending.with_for_update(skip_locked=True))).all()
    image_service = ImageService()
    for row in rows:
        try:
            await asyncio.to_thread(image_service.delete_images, {"image_path": row.key})
        except (OSError, ValueError):
            logger.exception("Could not delete image %s", row.key)
            row.retry_at = datetime.now(UTC) + timedelta(minutes=5)
        else:
            await db.delete(row)
    await db.commit()
