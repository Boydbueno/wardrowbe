import os
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from app.config import get_settings


class InvalidObjectKey(ValueError):
    """The key cannot name an object in this store."""


def split_object_key(key: str) -> list[str]:
    """Validate a relative storage key before using it on disk or in a bucket."""
    parts = key.split("/")
    if any(part in ("", ".", "..") for part in parts) or any(
        char in key for char in ("\\", ":", "\x00")
    ):
        raise InvalidObjectKey(key)
    return parts


@dataclass(frozen=True)
class StoredObject:
    """Contents and modification time read from one version of an object."""

    content: bytes
    last_modified: datetime


class ObjectStore(Protocol):
    """Store bytes by relative, slash-delimited key. Report I/O failures as OSError."""

    def read(self, key: str) -> bytes:
        """Return the object or raise FileNotFoundError if it is missing."""
        ...

    def read_with_metadata(self, key: str) -> StoredObject:
        """Return the bytes and timezone-aware modification time of the same version."""
        ...

    def write(self, key: str, data: bytes) -> None:
        """Store or replace the bytes at a key."""
        ...

    def delete(self, key: str) -> None:
        """Remove the object if it exists."""
        ...


class FileSystemStorage:
    """Store objects beneath a local directory."""

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        path = self._root.joinpath(*split_object_key(key))
        if not path.resolve().is_relative_to(self._root):
            raise InvalidObjectKey(key)
        return path

    def read(self, key: str) -> bytes:
        """Read an object's contents."""
        return self._path(key).read_bytes()

    def read_with_metadata(self, key: str) -> StoredObject:
        """Read one file's contents and modification time."""
        # An atomic replacement can change what the key points to while it is being
        # served. Read the metadata from the same open file as the contents.
        with self._path(key).open("rb") as file:
            modified = datetime.fromtimestamp(os.fstat(file.fileno()).st_mtime, UTC)
            return StoredObject(file.read(), modified)

    def file_for_response(self, key: str) -> tuple[Path, os.stat_result]:
        """Resolve a local object for the HTTP file-serving fast path."""
        path = self._path(key)
        metadata = path.stat()
        if not stat.S_ISREG(metadata.st_mode):
            raise FileNotFoundError(key)
        return path, metadata

    def write(self, key: str, data: bytes) -> None:
        """Atomically publish or replace an object."""
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{uuid4().hex}.tmp")
        file = temporary.open("xb")
        try:
            with file:
                file.write(data)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def delete(self, key: str) -> None:
        """Delete an object if it exists."""
        self._path(key).unlink(missing_ok=True)


def get_object_store() -> ObjectStore:
    """Return the store for application-owned files."""
    settings = get_settings()
    if settings.image_storage_backend == "s3":
        from app.services.s3_storage import S3Storage

        return S3Storage(settings.s3_bucket, region=settings.s3_region, prefix=settings.s3_prefix)
    return FileSystemStorage(settings.storage_path)
