"""G3-02 image rules and private storage.

Decisions are the provisional ADR07 values in docs/G3_ADR07_ADR08_TAM_CHOT.md.
Change them there and here together once the team confirms.
"""
import hashlib
import os
import uuid
from pathlib import Path
from app.v3.database import BASE
from app.v3.service_errors import ServiceError

MIN_IMAGES_PER_LINE = 1
MAX_IMAGES_PER_LINE = 3
MAX_IMAGE_BYTES = 5 * 1024 * 1024
UPLOAD_DIR = Path(os.getenv('F6U_V3_UPLOAD_DIR', str(BASE / 'data' / 'uploads_v3')))
_EXT = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp'}


def detect_mime(data: bytes) -> str:
    """Decide the type from magic bytes. The client's filename and Content-Type are ignored."""
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    raise ServiceError(422, 'Unsupported image type; only JPEG, PNG or WEBP')


def check_size(data: bytes) -> None:
    if not data:
        raise ServiceError(422, 'Empty file')
    if len(data) > MAX_IMAGE_BYTES:
        raise ServiceError(413, 'Image exceeds the 5 MB limit')


def store(data: bytes, mime: str) -> tuple[str, str]:
    """Write bytes to private storage under a server-generated name. Returns (storage_key, sha256)."""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    key = uuid.uuid4().hex + _EXT[mime]
    path_for(key).write_bytes(data)
    return key, hashlib.sha256(data).hexdigest()


def path_for(key: str) -> Path:
    """Resolve a storage key to a path inside UPLOAD_DIR. Rejects anything that is not a plain name."""
    if not key or '/' in key or '\\' in key or '..' in key:
        raise ServiceError(404, 'Image not found')
    root = UPLOAD_DIR.resolve()
    path = (root / key).resolve()
    if path.parent != root:
        raise ServiceError(404, 'Image not found')
    return path


def remove(key: str) -> None:
    """Best-effort cleanup when a DB write fails after the file was stored."""
    try:
        path_for(key).unlink(missing_ok=True)
    except OSError:
        pass
