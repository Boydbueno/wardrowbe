from collections.abc import Mapping
from typing import Protocol

from fastapi.responses import Response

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


def get_object_store() -> ObjectStore:
    """Return the store for application-owned files."""
    from app.services.filesystem_storage import FileSystemStorage

    return FileSystemStorage(get_settings().storage_path)
