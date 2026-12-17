from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from PIL import Image
from sqlalchemy import func, update

from app.config import get_settings
from app.models.item import ClothingItem, ImageDeletion
from app.services.image_cleanup import commit_image_changes
from app.services.image_service import ImageService
from app.workers.image_worker import retry_image_deletions


def _file(key: str) -> Path:
    return Path(get_settings().storage_path) / key


def _jpeg() -> bytes:
    with BytesIO() as data:
        Image.new("RGB", (160, 100), "red").save(data, format="JPEG")
        return data.getvalue()


async def test_rolled_back_deletion_keeps_the_file(db_session, session_maker):
    key = f"{uuid4()}/photo.jpg"
    file = _file(key)
    file.parent.mkdir(parents=True)
    file.write_bytes(b"photo")

    with patch.object(db_session, "commit", side_effect=RuntimeError("Commit failed")):
        with pytest.raises(RuntimeError, match="Commit failed"):
            await commit_image_changes(db_session, {key})
    await db_session.rollback()
    await retry_image_deletions({"db_session_factory": session_maker})

    assert file.read_bytes() == b"photo"
    assert await db_session.get(ImageDeletion, key) is None


@pytest.mark.parametrize("bulk", [False, True])
async def test_item_deletion_retries_a_failed_additional_photo_cleanup(
    client, auth_headers, session_maker, monkeypatch, bulk
):
    upload = {"image": ("photo.jpg", _jpeg(), "image/jpeg")}
    created = await client.post(
        "/api/v1/items", headers=auth_headers, data={"skip_ai": "true"}, files=upload
    )
    assert created.status_code == 201, created.text
    item = created.json()
    item_url = f"/api/v1/items/{item['id']}"
    extra = await client.post(f"{item_url}/images", headers=auth_headers, files=upload)
    assert extra.status_code == 201, extra.text
    photo = extra.json()
    key = photo["image_path"]
    real_delete = ImageService.delete_images

    def fail_one_delete(service, paths):
        if key in paths.values():
            raise OSError("Temporary storage failure")
        real_delete(service, paths)

    with monkeypatch.context() as blocked:
        blocked.setattr(ImageService, "delete_images", fail_one_delete)
        if bulk:
            deleted = await client.post(
                "/api/v1/items/bulk/delete",
                headers=auth_headers,
                json={"item_ids": [item["id"]]},
            )
            assert deleted.status_code == 200 and deleted.json()["deleted"] == 1, deleted.text
        else:
            deleted = await client.delete(item_url, headers=auth_headers)
            assert deleted.status_code == 204, deleted.text

    assert _file(key).is_file()
    assert (await client.get(photo["image_url"])).status_code == 404
    for field in ("medium_path", "thumbnail_path"):
        assert not _file(photo[field]).exists()
    assert not _file(item["image_path"]).exists()

    async with session_maker() as db:
        assert await db.get(ClothingItem, UUID(item["id"])) is None
        assert await db.get(ImageDeletion, key) is not None
        await db.execute(
            update(ImageDeletion).where(ImageDeletion.key == key).values(retry_at=func.now())
        )
        await db.commit()
    await retry_image_deletions({"db_session_factory": session_maker})
    assert not _file(key).exists()
    async with session_maker() as db:
        assert await db.get(ImageDeletion, key) is None
