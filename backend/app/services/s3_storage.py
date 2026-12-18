from collections.abc import Iterator
from contextlib import closing, contextmanager
from functools import lru_cache

from boto3.session import Session
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.services.object_store import StoredObject, split_object_key


@lru_cache(maxsize=1)
def _client(region: str | None) -> BaseClient:
    # Create the client on first use in the storage thread. Credential discovery
    # can make network calls, and subsequent requests can reuse its connections.
    return Session().client(
        "s3",
        region_name=region,
        config=Config(
            connect_timeout=5,
            read_timeout=15,
            retries={"mode": "standard", "total_max_attempts": 3},
        ),
    )


@contextmanager
def _s3_errors(operation: str, key: str) -> Iterator[None]:
    try:
        yield
    except ClientError as error:
        code = error.response["Error"].get("Code")
        if code in {"NoSuchKey", "NotFound", "404"}:
            raise FileNotFoundError(key) from error
        raise OSError(f"S3 {operation} failed for {key} ({code})") from error
    except BotoCoreError as error:
        raise OSError(f"S3 {operation} failed for {key}") from error


class S3Storage:
    """Store private objects under a bucket and optional key prefix."""

    def __init__(self, bucket: str, *, region: str = "", prefix: str = "") -> None:
        self._bucket = bucket.strip()
        if not self._bucket:
            raise ValueError("S3_BUCKET is required")
        self._region = region.strip() or None
        prefix = prefix.strip().strip("/")
        self._prefix = "/".join(split_object_key(prefix)) + "/" if prefix else ""

    def _key(self, key: str) -> str:
        return self._prefix + "/".join(split_object_key(key))

    def read(self, key: str) -> bytes:
        """Read an object's contents."""
        return self.read_with_metadata(key).content

    def read_with_metadata(self, key: str) -> StoredObject:
        """Read the bytes and modification time from one S3 response."""
        object_key = self._key(key)
        with _s3_errors("read", key):
            response = _client(self._region).get_object(Bucket=self._bucket, Key=object_key)
            with closing(response["Body"]) as body:
                return StoredObject(body.read(), response["LastModified"])

    def write(self, key: str, data: bytes) -> None:
        """Store or replace an object using the bucket's access policy."""
        object_key = self._key(key)
        with _s3_errors("write", key):
            _client(self._region).put_object(Bucket=self._bucket, Key=object_key, Body=data)

    def delete(self, key: str) -> None:
        """Delete the current object, if present."""
        object_key = self._key(key)
        with _s3_errors("delete", key):
            _client(self._region).delete_object(Bucket=self._bucket, Key=object_key)
