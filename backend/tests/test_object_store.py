import os
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import func, update

from app.models.item import ImageDeletion
from app.services import background_removal, object_store
from app.services.ai_service import ClothingTags
from app.services.image_cleanup import commit_image_changes
from app.services.image_service import ImageService
from app.services.object_store import FileSystemStorage, InvalidObjectKey, StoredObject
from app.utils.signed_urls import sign_image_url
from app.workers import tagging
from app.workers.background_removal import remove_item_background_job
from app.workers.image_worker import retry_image_deletions


class MemoryStore:
    def __init__(self):
        self.data: dict[str, StoredObject] = {}
        self.fail_delete: str | None = None

    def read(self, key: str) -> bytes:
        return self.read_with_metadata(key).content

    def read_with_metadata(self, key: str) -> StoredObject:
        try:
            return self.data[key]
        except KeyError as e:
            raise FileNotFoundError(key) from e

    def write(self, key: str, data: bytes) -> None:
        self.data[key] = StoredObject(data, datetime.now(UTC))

    def delete(self, key: str) -> None:
        if key == self.fail_delete:
            raise OSError("Temporary storage failure")
        self.data.pop(key, None)


def _jpeg() -> bytes:
    with BytesIO() as data:
        Image.new("RGB", (160, 100), "red").save(data, format="JPEG")
        return data.getvalue()


def test_filesystem_storage_reads_existing_files_and_deletes_idempotently(tmp_path):
    root = tmp_path / "uploads"
    folder = root / "user"
    folder.mkdir(parents=True)
    (folder / "legacy.jpg").write_bytes(b"legacy")
    store = FileSystemStorage(root)

    assert store.read("user/legacy.jpg") == b"legacy"
    store.write("new-user/photo.jpg", b"new")
    assert store.read("new-user/photo.jpg") == b"new"
    store.delete("new-user/photo.jpg")
    store.delete("new-user/photo.jpg")
    with pytest.raises(FileNotFoundError):
        store.read("new-user/photo.jpg")

    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"outside")
    for key in ("../outside.jpg", str(outside), "user\\..\\outside.jpg"):
        with pytest.raises(InvalidObjectKey):
            store.read(key)
        with pytest.raises(InvalidObjectKey):
            store.write(key, b"unsafe")
        with pytest.raises(InvalidObjectKey):
            store.delete(key)
    assert outside.read_bytes() == b"outside"


async def test_failed_variant_write_discards_unpublished_objects():
    class FailingStore(MemoryStore):
        def write(self, key: str, data: bytes) -> None:
            super().write(key, data)
            if key.endswith("_medium.jpg"):
                raise OSError("Write interrupted")

    store = FailingStore()
    with pytest.raises(OSError, match="Write interrupted"):
        await ImageService(store).process_and_store(uuid4(), _jpeg(), "photo.jpg")
    assert not store.data


async def test_signed_image_headers_use_content_and_storage_modification_time(
    client, tmp_path, monkeypatch
):
    store = FileSystemStorage(tmp_path)
    monkeypatch.setattr("app.api.images.get_object_store", lambda: store)
    key = f"{uuid4()}/photo.jpg"
    url = sign_image_url(key)
    timestamp = datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC).timestamp()

    store.write(key, b"old")
    os.utime(tmp_path / key, (timestamp, timestamp))
    first = await client.get(url)
    assert first.status_code == 200 and first.content == b"old"
    assert first.headers["etag"] == f'W/"{sha256(b"old").hexdigest()}"'
    assert first.headers["last-modified"] == "Thu, 02 Jan 2025 03:04:05 GMT"
    assert first.headers["cache-control"] == "private, max-age=3600, must-revalidate"

    store.write(key, b"new")
    os.utime(tmp_path / key, (timestamp, timestamp))
    second = await client.get(url)
    assert second.status_code == 200 and second.content == b"new"
    assert second.headers["etag"] != first.headers["etag"]
    assert second.headers["last-modified"] == first.headers["last-modified"]


async def test_rolled_back_image_deletion_leaves_the_object_in_place(
    db_session, session_maker, monkeypatch
):
    store = MemoryStore()
    monkeypatch.setattr(object_store, "FileSystemStorage", lambda root: store)
    key = f"{uuid4()}/photo.jpg"
    store.write(key, b"photo")

    with patch.object(db_session, "commit", side_effect=RuntimeError("Commit failed")):
        with pytest.raises(RuntimeError, match="Commit failed"):
            await commit_image_changes(db_session, {key})
    await db_session.rollback()
    await retry_image_deletions({"db_session_factory": session_maker})

    assert store.read(key) == b"photo"
    assert await db_session.get(ImageDeletion, key) is None


async def test_photo_lifecycle_with_no_filesystem_paths(
    client, auth_headers, session_maker, monkeypatch
):
    store = MemoryStore()
    monkeypatch.setattr(object_store, "FileSystemStorage", lambda root: store)
    redis = AsyncMock()
    redis.enqueue_job.return_value = SimpleNamespace(job_id=str(uuid4()))
    monkeypatch.setattr("app.api.items.create_pool", AsyncMock(return_value=redis))
    analyzed = AsyncMock(return_value=ClothingTags(type="shirt", primary_color="red"))
    monkeypatch.setattr(
        tagging, "AIService", lambda **kwargs: SimpleNamespace(analyze_image=analyzed)
    )
    monkeypatch.setattr(
        background_removal,
        "get_provider",
        lambda: SimpleNamespace(remove=lambda image: image.convert("RGBA")),
    )
    worker = {"db_session_factory": session_maker}
    upload = {"image": ("photo.jpg", _jpeg(), "image/jpeg")}

    created = await client.post("/api/v1/items", headers=auth_headers, files=upload)
    assert created.status_code == 201, created.text
    item = created.json()
    item_url = f"/api/v1/items/{item['id']}"
    original_key = item["image_path"]
    original = store.read(original_key)
    assert redis.enqueue_job.call_args.args == ("tag_item_image", item["id"], original_key)
    served = await client.get(item["image_url"])
    assert served.status_code == 200 and served.content == original
    assert served.headers["etag"] == f'W/"{sha256(original).hexdigest()}"'
    assert served.headers["last-modified"]
    assert (await tagging.tag_item_image(worker, item["id"], f"/data/uploads/{original_key}"))[
        "status"
    ] == "success"
    analyzed.assert_awaited_once_with(original, locale="en")

    removal = await client.post(
        f"{item_url}/remove-background", headers=auth_headers, json={"bg_color": "#ffffff"}
    )
    assert removal.status_code == 200, removal.text
    result = await remove_item_background_job(
        {**worker, "job_id": removal.json()["job_id"]}, item["id"], "#ffffff"
    )
    assert result["status"] == "success"
    assert store.read(original_key) == original
    undone = await client.post(f"{item_url}/restore-original", headers=auth_headers)
    assert undone.status_code == 200, undone.text
    assert original_key not in store.data

    extra = await client.post(f"{item_url}/images", headers=auth_headers, files=upload)
    assert extra.status_code == 201, extra.text
    key = extra.json()["image_path"]
    store.fail_delete = key
    deleted = await client.delete(item_url, headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    assert set(store.data) == {key}
    assert (await client.get(extra.json()["image_url"])).status_code == 404

    store.fail_delete = None
    async with session_maker() as db:
        assert await db.get(ImageDeletion, key) is not None
        await db.execute(
            update(ImageDeletion).where(ImageDeletion.key == key).values(retry_at=func.now())
        )
        await db.commit()
    await retry_image_deletions(worker)
    assert not store.data
    async with session_maker() as db:
        assert await db.get(ImageDeletion, key) is None
