"""G3-02 image rules and private storage.

Decisions are the provisional ADR07 values in docs/G3_ADR07_ADR08_TAM_CHOT.md.
Change them there and here together once the team confirms.
"""
import hashlib
from io import BytesIO
import os
import uuid
from pathlib import Path
try:
    from PIL import Image
except ImportError:  # decoder missing: uploads must fail closed
    Image = None
from app.v3.database import BASE
from app.v3.review_service import ReviewError, verify_evidence_bytes  # R2-03: same guard as G6 approval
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


MAX_PIXELS = 25_000_000  # provisional ADR07 value; change together with docs/G3_ADR07_ADR08_TAM_CHOT.md
# R2-03: same per-side bound G6 applies (review_service.MAX_IMAGE_DIMENSION). Guarded by a parity test.
MAX_IMAGE_DIMENSION = 10_000
_PIL_FORMAT = {'image/jpeg': 'JPEG', 'image/png': 'PNG', 'image/webp': 'WEBP'}


def verify_image(data: bytes, mime: str) -> None:
    """R1-02: the bytes must really decode as the claimed format. A magic-byte signature is not enough."""
    if Image is None:
        raise ServiceError(503, 'Image decoder unavailable; uploads are disabled')
    try:
        with Image.open(BytesIO(data)) as probe:
            if probe.format != _PIL_FORMAT[mime]:
                raise ServiceError(422, 'Image content does not match its type')
            width, height = probe.size
            if width <= 0 or height <= 0 or width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
                raise ServiceError(422, 'Image dimensions exceed the allowed size')
            if width * height > MAX_PIXELS:
                raise ServiceError(422, 'Image has too many pixels')
            probe.verify()
        with Image.open(BytesIO(data)) as img:
            img.load()  # full decode: catches truncated or corrupt data
        verify_evidence_bytes(mime, data)  # R2-03: structure + decode + dimension rules as G6
    except ServiceError:
        raise
    except ReviewError as exc:
        if exc.status_code == 503:
            raise ServiceError(503, 'Image decoder unavailable; uploads are disabled') from exc
        raise ServiceError(422, 'Image is outside the evidence safety limits') from exc
    except Exception:
        raise ServiceError(422, 'Image cannot be decoded')


def verify_stored(key: str, sha256: str) -> None:
    """R1-02: the stored file must still exist and still match the hash recorded at upload."""
    path = path_for(key)
    if not path.is_file():
        raise ServiceError(409, 'A stored photo is missing; please upload it again')
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        raise ServiceError(409, 'A stored photo changed on disk; please upload it again')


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
