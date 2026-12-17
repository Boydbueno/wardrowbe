from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO

import boto3
import pytest
from botocore.exceptions import EndpointConnectionError
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber
from PIL import Image
from pydantic import ValidationError

from app.config import Settings
from app.services import object_store, s3_storage
from app.services.image_service import VARIANTS, ImageService
from app.services.object_store import FileSystemStorage, InvalidObjectKey, StoredObject
from app.services.s3_storage import S3Storage

BUCKET = "wardrowbe-private-test"
REGION = "eu-west-1"
MODIFIED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@pytest.fixture
def aws_client(monkeypatch):
    client = boto3.session.Session(
        aws_access_key_id="test", aws_secret_access_key="test", region_name=REGION
    ).client("s3")
    monkeypatch.setattr(s3_storage, "_client", lambda region: client)
    yield client
    client.close()


def _objects(key: str) -> dict[str, str]:
    return {"Bucket": BUCKET, "Key": f"photos/{key}"}


def test_storage_configuration(monkeypatch):
    monkeypatch.setattr(object_store, "get_settings", lambda: Settings(_env_file=None))
    monkeypatch.delenv("IMAGE_STORAGE_BACKEND", raising=False)
    monkeypatch.setenv("S3_BUCKET", BUCKET)
    assert isinstance(object_store.get_object_store(), FileSystemStorage)

    monkeypatch.setenv("IMAGE_STORAGE_BACKEND", "s3")
    assert isinstance(object_store.get_object_store(), S3Storage)

    monkeypatch.setenv("S3_BUCKET", "  ")
    with pytest.raises(ValidationError, match="S3_BUCKET is required"):
        Settings(_env_file=None)


def test_s3_put_get_and_delete_use_the_same_key_and_close_the_body(aws_client):
    key = "user/photo.jpg"
    payload = b"private photo"
    buffer = BytesIO(payload)
    body = StreamingBody(buffer, len(payload))
    with Stubber(aws_client) as stub:
        stub.add_response("put_object", {}, {**_objects(key), "Body": payload})
        stub.add_response("get_object", {"Body": body, "LastModified": MODIFIED}, _objects(key))
        stub.add_response("delete_object", {}, _objects(key))
        stub.add_response("delete_object", {}, _objects(key))

        store = S3Storage(BUCKET, region=REGION, prefix="/photos/")
        store.write(key, payload)
        assert store.read_with_metadata(key) == StoredObject(payload, MODIFIED)
        assert buffer.closed
        store.delete(key)
        store.delete(key)
        stub.assert_no_pending_responses()


@pytest.mark.parametrize(
    ("code", "status", "error"),
    [
        ("NoSuchKey", 404, FileNotFoundError),
        ("AccessDenied", 403, OSError),
        ("NoSuchBucket", 404, OSError),
    ],
)
def test_s3_distinguishes_missing_keys_from_service_failures(aws_client, code, status, error):
    key = "user/missing.jpg"
    with Stubber(aws_client) as stub:
        stub.add_client_error(
            "get_object",
            service_error_code=code,
            http_status_code=status,
            expected_params=_objects(key),
        )
        with pytest.raises(error) as failure:
            S3Storage(BUCKET, prefix="photos").read(key)
        assert type(failure.value) is error
        stub.assert_no_pending_responses()


def test_s3_connection_errors_are_reported_as_storage_failures(aws_client, monkeypatch):
    def unavailable(**kwargs):
        raise EndpointConnectionError(endpoint_url="https://s3.example.test")

    monkeypatch.setattr(aws_client, "put_object", unavailable)
    with pytest.raises(OSError, match="S3 write failed"):
        S3Storage(BUCKET).write("user/photo.jpg", b"photo")


def test_s3_rejects_non_relative_keys_before_making_a_request(aws_client):
    store = S3Storage(BUCKET, prefix="photos")
    with Stubber(aws_client), pytest.raises(InvalidObjectKey):
        store.write("../other/photo.jpg", b"photo")


async def test_s3_upload_signed_delivery_and_deletion(
    aws_client, client, auth_headers, test_user, monkeypatch
):
    monkeypatch.setenv("IMAGE_STORAGE_BACKEND", "s3")
    monkeypatch.setenv("S3_BUCKET", BUCKET)
    monkeypatch.setenv("S3_REGION", REGION)
    monkeypatch.setenv("S3_PREFIX", "photos")
    monkeypatch.setattr(object_store, "get_settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr(ImageService, "_generate_filename", lambda self, ext=".jpg": "photo" + ext)
    with BytesIO() as data:
        Image.new("RGB", (160, 100), "navy").save(data, format="JPEG")
        payload = data.getvalue()
    keys = [f"{test_user.id}/photo{variant.suffix}.jpg" for variant in VARIANTS]

    with Stubber(aws_client) as stub:
        for key in keys:
            stub.add_response("put_object", {}, {**_objects(key), "Body": ANY})
        stub.add_response(
            "get_object",
            {"Body": StreamingBody(BytesIO(payload), len(payload)), "LastModified": MODIFIED},
            _objects(keys[0]),
        )
        for key in keys:
            stub.add_response("delete_object", {}, _objects(key))
        stub.add_client_error(
            "get_object",
            service_error_code="NoSuchKey",
            http_status_code=404,
            expected_params=_objects(keys[0]),
        )

        created = await client.post(
            "/api/v1/items",
            headers=auth_headers,
            data={"skip_ai": "true"},
            files={"image": ("photo.jpg", payload, "image/jpeg")},
        )
        assert created.status_code == 201, created.text
        photo = created.json()
        assert photo["image_path"] == keys[0]
        assert (await client.get(photo["image_url"].split("?")[0])).status_code == 401
        served = await client.get(photo["image_url"])
        assert served.status_code == 200 and served.content == payload
        assert served.headers["cache-control"].startswith("private")
        assert served.headers["etag"] == f'W/"{sha256(payload).hexdigest()}"'
        assert served.headers["last-modified"] == "Fri, 02 Jan 2026 03:04:05 GMT"
        deleted = await client.delete(f"/api/v1/items/{photo['id']}", headers=auth_headers)
        assert deleted.status_code == 204, deleted.text
        assert (await client.get(photo["image_url"])).status_code == 404
        stub.assert_no_pending_responses()
