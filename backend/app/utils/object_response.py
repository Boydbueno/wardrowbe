from datetime import UTC
from email.utils import format_datetime
from hashlib import sha256

from fastapi.responses import FileResponse, Response

from app.services.object_store import StoredFile, StoredObject


def object_response(
    obj: StoredObject | StoredFile, *, media_type: str, headers: dict[str, str]
) -> Response:
    """Serve stored content using its available representation."""
    if isinstance(obj, StoredFile):
        return FileResponse(
            obj.path, stat_result=obj.stat_result, media_type=media_type, headers=headers
        )

    return Response(
        content=obj.content,
        media_type=media_type,
        headers={
            **headers,
            # The same image can have different wire encodings through the proxy.
            "ETag": f'W/"{sha256(obj.content).hexdigest()}"',
            "Last-Modified": format_datetime(obj.last_modified.astimezone(UTC), usegmt=True),
        },
    )
