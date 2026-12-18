from pathlib import Path

from app.config import get_settings
from app.services.object_store import get_object_store


def stored_image_file(key: str = "") -> Path:
    """Inspect the filesystem backend directly without exposing its paths to app code."""
    return Path(get_settings().storage_path) / key


def write_tagging_fixture(key: str) -> str:
    """Supply bytes where the test replaces AI preprocessing with a stub."""
    get_object_store().write(key, b"photo fixture")
    return key
