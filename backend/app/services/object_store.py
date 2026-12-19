import os
import stat
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from app.config import get_settings


class InvalidObjectKey(ValueError):
    """The key cannot name an object in this store."""


@dataclass(frozen=True)
class StoredObject:
    """Contents and modification time read from one version of an object."""

    content: bytes
    last_modified: datetime


@dataclass(frozen=True)
class StoredFile:
    """An object available as a local file, with metadata for file serving."""

    path: Path
    stat_result: os.stat_result


class ObjectStore(Protocol):
    """Store bytes by relative, slash-delimited key. Report I/O failures as OSError."""

    def read(self, key: str) -> bytes:
        """Return the object or raise FileNotFoundError if it is missing."""
        ...

    def read_with_metadata(self, key: str) -> StoredObject | StoredFile:
        """Return an object and its metadata for serving, or raise FileNotFoundError."""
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
        parts = key.split("/")
        if any(part in ("", ".", "..") for part in parts) or any(
            char in key for char in ("\\", ":", "\x00")
        ):
            raise InvalidObjectKey(key)
        path = self._root.joinpath(*parts)
        if not path.resolve().is_relative_to(self._root):
            raise InvalidObjectKey(key)
        return path

    def read(self, key: str) -> bytes:
        """Read an object's contents."""
        return self._path(key).read_bytes()

    def read_with_metadata(self, key: str) -> StoredFile:
        """Return a file reference and metadata without loading its contents into memory."""
        path = self._path(key)
        metadata = path.stat()
        if not stat.S_ISREG(metadata.st_mode):
            raise FileNotFoundError(key)
        return StoredFile(path, metadata)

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
    return FileSystemStorage(get_settings().storage_path)
