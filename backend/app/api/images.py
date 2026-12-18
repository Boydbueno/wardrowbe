import asyncio
import re
from datetime import UTC
from email.utils import format_datetime
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import FileResponse, Response

from app.database import DbSession
from app.models import User
from app.services.family_service import FamilyService
from app.services.image_service import IMAGE_MIME_TYPES
from app.services.object_store import FileSystemStorage, InvalidObjectKey, get_object_store
from app.utils.auth import get_current_user_optional
from app.utils.errors import CodedHTTPException
from app.utils.signed_urls import verify_signature

router = APIRouter(prefix="/images", tags=["Images"])

FILENAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+\.(jpg|jpeg|png|webp)$")


@router.get("/{user_id}/{filename}")
async def get_image(
    user_id: str,
    filename: str,
    db: DbSession,
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
    expires: str | None = Query(None),
    sig: str | None = Query(None),
) -> Response:
    """Serve a stored photo after checking its signature or the viewer's access."""
    try:
        UUID(user_id)
    except ValueError as e:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "INVALID_IMAGE_PATH", "Invalid user ID format"
        ) from e

    if not FILENAME_PATTERN.match(filename):
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "INVALID_IMAGE_PATH", "Invalid filename format"
        )

    path = f"{user_id}/{filename}"
    can_access = False

    if expires and sig:
        if verify_signature(path, expires, sig):
            can_access = True

    if not can_access and current_user:
        if str(current_user.id) == user_id:
            can_access = True
        elif current_user.family_id:
            family_service = FamilyService(db)
            family = await family_service.get_by_id(current_user.family_id)
            if family:
                family_user_ids = [str(m.id) for m in family.members]
                can_access = user_id in family_user_ids

    if not can_access:
        raise CodedHTTPException(status.HTTP_401_UNAUTHORIZED, "ACCESS_DENIED", "Access denied")

    ext = filename.rsplit(".", 1)[-1].lower()
    content_type = IMAGE_MIME_TYPES.get(f".{ext}", "image/jpeg")
    headers = {"Cache-Control": "private, max-age=3600, must-revalidate"}
    store = get_object_store()

    try:
        if isinstance(store, FileSystemStorage):
            # Keep Starlette's file streaming, ranges, and validators for local objects.
            file, metadata = await asyncio.to_thread(store.file_for_response, path)
            return FileResponse(
                file, stat_result=metadata, media_type=content_type, headers=headers
            )
        image = await asyncio.to_thread(store.read_with_metadata, path)
    except InvalidObjectKey as e:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "INVALID_IMAGE_PATH", "Invalid path"
        ) from e
    except (FileNotFoundError, IsADirectoryError) as e:
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND, "IMAGE_NOT_FOUND", "Image not found"
        ) from e

    return Response(
        content=image.content,
        media_type=content_type,
        headers={
            **headers,
            # The same image can have different wire encodings through the proxy.
            "ETag": f'W/"{sha256(image.content).hexdigest()}"',
            "Last-Modified": format_datetime(image.last_modified.astimezone(UTC), usegmt=True),
        },
    )
