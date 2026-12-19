import os
import stat
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from fastapi.responses import FileResponse, Response

from app.config import get_settings


class InvalidObjectKey(ValueError):
    """The key cannot name an object in this store."""


class ObjectStore(Protocol):
    """Store bytes by relative, slash-delimited key. Report I/O failures as OSError."""

    def read(self, key: str) -> bytes:
        """Return the object or raise FileNotFoundError if it is missing."""
        ...

    def get_response(
        self,
        key: str,
        *,
        request_headers: Mapping[str, str],
        media_type: str,
        headers: Mapping[str, str],
    ) -> Response:
        """Serve an object with its metadata, honoring range requests when supported.

        Raise FileNotFoundError if the object is missing. Request headers allow
        remote stores to pass conditions and ranges to their storage provider.
        """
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

    def get_response(
        self,
        key: str,
        *,
        request_headers: Mapping[str, str],
        media_type: str,
        headers: Mapping[str, str],
    ) -> FileResponse:
        """Let Starlette stream the file and handle request ranges and validators."""
        path = self._path(key)
        metadata = path.stat()
        if not stat.S_ISREG(metadata.st_mode):
            raise FileNotFoundError(key)
        return FileResponse(path, stat_result=metadata, media_type=media_type, headers=headers)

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
