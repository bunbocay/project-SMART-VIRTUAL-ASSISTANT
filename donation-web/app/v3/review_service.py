"""Admin review workflows for Donor (mandatory) and Recipient (exception) forms (G6-01..03).

All multi-table mutations run inside a single ``get_db(write=True)`` transaction
and pass the active ``sqlite3.Connection`` directly to G3/G4 service ports.
"""
from __future__ import annotations

import hashlib
import importlib
import inspect
import io
import json
import os
import re
import sqlite3
import struct
import threading
import zlib
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from fastapi import HTTPException

import app.v3.database as db_mod
from app.v3.auth import utc
from app.v3.catalog import BY_ID, catalog_drift, read_catalog_sync_status, validate_request_requirements, unconfirmed_functional_fields, read_intake_expiry_days
from app.v3.contracts import (
    DonationLineOut,
    DonationOut,
    DonationReviewIn,
    RequestLineOut,
    RequestOut,
    ReviewIn,
    Supply,
)
from app.v3.database import SCHEMA_VERSION, get_db
from app.v3.ports import InventoryService, RequestService
from app.v3.verification import CONDITION_RANK, VN_TZ, VerificationError, check_supply_safety

ALLOWED_IMAGE_MIMES = frozenset({"image/jpeg", "image/png", "image/webp"})
EXPECTED_PIL_FORMAT: dict[str, str] = {
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/webp": "WEBP",
}
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MiB
MAX_IMAGE_DIMENSION = 10_000
MAX_IMAGE_PIXELS = 25_000_000
SAFE_KEY_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
KNOWN_FAMILIES = frozenset(spec["family"] for spec in BY_ID.values())


class ReviewError(Exception):
    """Domain error mapped to HTTP status codes in the admin router."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(f"[{code}] {message}")


def translate_port_error(exc: Exception, default_code: str) -> ReviewError | None:
    """Translate 4xx domain/validation errors from real G3/G4 ports cleanly (no HTTP 500)."""
    if isinstance(exc, ReviewError):
        return exc
    if isinstance(exc, HTTPException) and 400 <= exc.status_code < 500:
        return ReviewError(exc.status_code, default_code, str(exc.detail))
    status = getattr(exc, "status_code", None)
    if not isinstance(status, int):
        status = getattr(exc, "status", None)
    if isinstance(status, int) and 400 <= status < 500:
        code = getattr(exc, "code", None) or default_code
        msg = getattr(exc, "message", None) or getattr(exc, "detail", None) or str(exc)
        return ReviewError(status, str(code), str(msg))
    if type(exc).__name__ == "ServiceError":
        code = getattr(exc, "code", None) or default_code
        msg = getattr(exc, "message", None) or getattr(exc, "detail", None) or str(exc)
        return ReviewError(422, str(code), str(msg))
    if isinstance(exc, ValueError):
        return ReviewError(422, default_code, str(exc))
    return None


def _get_trusted_upload_root(
    inventory_service: Any = None,
    upload_dir_override: Path | None = None,
) -> Path:
    """Return the single trusted upload root directory (no multi-root guessing)."""
    if upload_dir_override is not None:
        return Path(upload_dir_override)

    if inventory_service is not None:
        for attr in ("UPLOAD_DIR", "upload_dir"):
            val = getattr(inventory_service, attr, None)
            if val is not None:
                return Path(val)

    try:
        media_mod = importlib.import_module("app.v3.donation_media")
        media_root = getattr(media_mod, "UPLOAD_DIR", None)
        if media_root is not None:
            return Path(media_root)
    except ImportError:
        pass

    env_dir = os.getenv("F6U_V3_UPLOAD_DIR")
    if env_dir and env_dir.strip():
        return Path(env_dir).expanduser()

    return db_mod.DB_PATH.parent / "uploads"


def _parse_safe_storage_key(storage_key: str, image_id: int) -> tuple[str, ...]:
    """Validate strict relative storage_key format (reject absolute, traversal, backslashes, control chars)."""
    if not isinstance(storage_key, str) or not storage_key or storage_key.strip() != storage_key:
        raise ReviewError(422, "INVALID_EVIDENCE_IMAGE", f"Image {image_id} has invalid storage key format")
    if (
        "\x00" in storage_key
        or "\\" in storage_key
        or ":" in storage_key
        or storage_key.startswith("/")
        or "//" in storage_key
    ):
        raise ReviewError(422, "INVALID_EVIDENCE_IMAGE", f"Image {image_id} storage key is outside trusted storage")
    if Path(storage_key).is_absolute():
        raise ReviewError(422, "INVALID_EVIDENCE_IMAGE", f"Image {image_id} storage key must be relative")
    parts = PurePosixPath(storage_key).parts
    if not parts or any(seg in ("", ".", "..") or not SAFE_KEY_SEGMENT_RE.match(seg) for seg in parts):
        raise ReviewError(422, "INVALID_EVIDENCE_IMAGE", f"Image {image_id} storage key contains disallowed segments")
    return parts


def _resolve_evidence_image_path(
    storage_key: str,
    image_id: int,
    *,
    inventory_service: Any = None,
    upload_dir_override: Path | None = None,
) -> Path:
    """Resolve storage_key strictly inside the single trusted root with symlink containment checks."""
    parts = _parse_safe_storage_key(storage_key, image_id)
    raw_root = _get_trusted_upload_root(
        inventory_service=inventory_service,
        upload_dir_override=upload_dir_override,
    )
    trusted_root = raw_root.resolve(strict=False)

    candidate: Path | None = None
    if inventory_service is not None:
        for resolver_name in ("resolve_image_path", "get_image_path"):
            resolver = getattr(inventory_service, resolver_name, None)
            if callable(resolver):
                try:
                    candidate = Path(resolver(storage_key))
                except Exception as exc:
                    raise ReviewError(
                        422,
                        "INVALID_EVIDENCE_IMAGE",
                        f"Image {image_id} rejected by media resolver",
                    ) from exc
                break

    if candidate is None:
        candidate = trusted_root.joinpath(*parts)
        walk = trusted_root
        for seg in parts:
            walk = walk / seg
            if walk.is_symlink():
                raise ReviewError(
                    422,
                    "INVALID_EVIDENCE_IMAGE",
                    f"Image {image_id} symlink path is not permitted",
                )
    else:
        if candidate.is_symlink():
            raise ReviewError(
                422,
                "INVALID_EVIDENCE_IMAGE",
                f"Image {image_id} symlink path is not permitted",
            )

    if not candidate.exists():
        raise ReviewError(
            422,
            "MISSING_EVIDENCE_IMAGE_FILE",
            f"Evidence image file is missing on disk for image {image_id}",
        )

    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise ReviewError(
            422,
            "MISSING_EVIDENCE_IMAGE_FILE",
            f"Cannot resolve evidence image file for image {image_id}",
        ) from exc

    try:
        inside = resolved.is_relative_to(trusted_root)
    except ValueError:
        inside = False
    if not inside:
        raise ReviewError(
            422,
            "INVALID_EVIDENCE_IMAGE",
            f"Image {image_id} resolves outside trusted upload root",
        )
    if not resolved.is_file():
        raise ReviewError(
            422,
            "MISSING_EVIDENCE_IMAGE_FILE",
            f"Evidence image {image_id} is not a regular file",
        )
    return resolved


def _check_dimensions(width: int, height: int, image_id: int) -> None:
    if (
        width <= 0
        or height <= 0
        or width > MAX_IMAGE_DIMENSION
        or height > MAX_IMAGE_DIMENSION
        or width * height > MAX_IMAGE_PIXELS
    ):
        raise ReviewError(
            422,
            "CORRUPT_EVIDENCE_IMAGE",
            f"Image {image_id} dimensions are out of allowed safety bounds",
        )


def _validate_png_structure(raw: bytes, image_id: int) -> None:
    if len(raw) < 33 or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} is not a valid PNG")
    pos = 8
    seen_ihdr = False
    seen_iend = False
    idat_chunks: list[bytes] = []
    while pos + 12 <= len(raw):
        chunk_len = struct.unpack(">I", raw[pos : pos + 4])[0]
        chunk_type = raw[pos + 4 : pos + 8]
        data_start = pos + 8
        data_end = data_start + chunk_len
        crc_end = data_end + 4
        if crc_end > len(raw):
            raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} PNG chunk is truncated")
        chunk_data = raw[data_start:data_end]
        expected_crc = struct.unpack(">I", raw[data_end:crc_end])[0]
        actual_crc = zlib.crc32(chunk_type + chunk_data) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} PNG CRC check failed")
        if not seen_ihdr:
            if chunk_type != b"IHDR" or chunk_len != 13:
                raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} PNG missing valid IHDR")
            width, height = struct.unpack(">II", chunk_data[:8])
            _check_dimensions(width, height, image_id)
            seen_ihdr = True
        elif chunk_type == b"IDAT":
            idat_chunks.append(chunk_data)
        elif chunk_type == b"IEND":
            if chunk_len != 0 or crc_end != len(raw):
                raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} PNG has malformed IEND")
            seen_iend = True
            pos = crc_end
            break
        pos = crc_end
    if not seen_ihdr or not seen_iend or not idat_chunks or pos != len(raw):
        raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} PNG stream is incomplete")


def _validate_jpeg_structure(raw: bytes, image_id: int) -> None:
    if len(raw) < 16 or not raw.startswith(b"\xff\xd8") or not raw.endswith(b"\xff\xd9"):
        raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} is not a valid JPEG")
    pos = 2
    seen_sof = False
    seen_sos = False
    sof_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    standalone = {0x01, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9}
    while pos + 2 <= len(raw):
        if raw[pos] != 0xFF:
            raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} JPEG marker stream is corrupt")
        while pos < len(raw) and raw[pos] == 0xFF:
            pos += 1
        if pos >= len(raw):
            break
        marker = raw[pos]
        pos += 1
        if marker == 0xD9:
            break
        if marker in standalone:
            continue
        if pos + 2 > len(raw):
            raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} JPEG segment header is truncated")
        seg_len = struct.unpack(">H", raw[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > len(raw):
            raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} JPEG segment is truncated")
        if marker in sof_markers:
            if seg_len < 7:
                raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} JPEG SOF header is truncated")
            height, width = struct.unpack(">HH", raw[pos + 3 : pos + 7])
            _check_dimensions(width, height, image_id)
            seen_sof = True
        if marker == 0xDA:
            seen_sos = True
            break
        pos += seg_len
    if not seen_sof or not seen_sos:
        raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} JPEG missing frame or scan data")


def _validate_webp_structure(raw: bytes, image_id: int) -> None:
    if len(raw) < 20 or raw[:4] != b"RIFF" or raw[8:12] != b"WEBP":
        raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} is not a valid WebP")
    riff_size = struct.unpack("<I", raw[4:8])[0]
    if riff_size + 8 != len(raw):
        raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} WebP RIFF size mismatch")
    chunk_fourcc = raw[12:16]
    chunk_size = struct.unpack("<I", raw[16:20])[0]
    if 20 + chunk_size > len(raw):
        raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} WebP chunk is truncated")
    if chunk_fourcc == b"VP8 " and chunk_size >= 10:
        if raw[23:26] != b"\x9d\x01\x2a":
            raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} WebP VP8 start code invalid")
        width = struct.unpack("<H", raw[26:28])[0] & 0x3FFF
        height = struct.unpack("<H", raw[28:30])[0] & 0x3FFF
        _check_dimensions(width, height, image_id)
    elif chunk_fourcc == b"VP8L" and chunk_size >= 5:
        if raw[20] != 0x2F:
            raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} WebP VP8L signature invalid")
        bits = struct.unpack("<I", raw[21:25])[0]
        width = (bits & 0x3FFF) + 1
        height = ((bits >> 14) & 0x3FFF) + 1
        _check_dimensions(width, height, image_id)
    elif chunk_fourcc == b"VP8X" and chunk_size >= 10:
        width = 1 + int.from_bytes(raw[24:27], "little")
        height = 1 + int.from_bytes(raw[27:30], "little")
        _check_dimensions(width, height, image_id)
    else:
        raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} WebP chunk format unsupported")


_PIL_CONFIG_LOCK = threading.Lock()
_PIL_CONFIGURED = False


def _load_pillow_decoder():
    global _PIL_CONFIGURED
    try:
        from PIL import Image, ImageFile  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ReviewError(
            503,
            "IMAGE_DECODER_UNAVAILABLE",
            "Image verification is unavailable; approval cannot proceed",
        ) from exc
    if not _PIL_CONFIGURED:
        with _PIL_CONFIG_LOCK:
            if not _PIL_CONFIGURED:
                ImageFile.LOAD_TRUNCATED_IMAGES = False
                Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
                _PIL_CONFIGURED = True
    return Image


def _decode_and_verify_image_bytes(mime_type: str, raw_bytes: bytes, image_id: int) -> None:
    """Strictly verify real image decodability, format match, and bounded dimensions (R5-05 / R6-01)."""
    if len(raw_bytes) <= 0 or len(raw_bytes) > MAX_IMAGE_BYTES:
        raise ReviewError(422, "CORRUPT_EVIDENCE_IMAGE", f"Image {image_id} exceeds allowed byte size bounds")

    if mime_type == "image/png":
        _validate_png_structure(raw_bytes, image_id)
    elif mime_type == "image/jpeg":
        _validate_jpeg_structure(raw_bytes, image_id)
    elif mime_type == "image/webp":
        _validate_webp_structure(raw_bytes, image_id)
    else:
        raise ReviewError(422, "INVALID_EVIDENCE_IMAGE", f"Image {image_id} has unsupported mime_type")

    Image = _load_pillow_decoder()
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            if img.format != EXPECTED_PIL_FORMAT[mime_type]:
                raise ReviewError(
                    422,
                    "CORRUPT_EVIDENCE_IMAGE",
                    f"Image {image_id} decoded format does not match declared mime_type",
                )
            _check_dimensions(img.width, img.height, image_id)
            img.verify()
        with Image.open(io.BytesIO(raw_bytes)) as img:
            _check_dimensions(img.width, img.height, image_id)
            img.load()
    except ReviewError:
        raise
    except Exception as exc:
        raise ReviewError(
            422,
            "CORRUPT_EVIDENCE_IMAGE",
            f"Image {image_id} failed full image decode verification",
        ) from exc


def verify_evidence_bytes(mime_type: str, raw_bytes: bytes, image_id: int = 0) -> None:
    """Public entry for G3 upload checks (R2-03): the same structure, decode, format and dimension rules
    G6 applies at approval. Raises ReviewError when G6 would refuse the photo."""
    _decode_and_verify_image_bytes(mime_type, raw_bytes, image_id)


def _verify_evidence_image_on_disk(
    img: sqlite3.Row,
    revision: int,
    *,
    inventory_service: Any = None,
    upload_dir_override: Path | None = None,
) -> None:
    """Verify metadata, trusted-root containment, byte size, SHA-256, and real image decode."""
    image_id = int(img["id"])
    if (
        not img["storage_key"]
        or img["mime_type"] not in ALLOWED_IMAGE_MIMES
        or int(img["byte_size"]) <= 0
        or int(img["byte_size"]) > MAX_IMAGE_BYTES
        or len(str(img["sha256"])) != 64
    ):
        raise ReviewError(
            422,
            "INVALID_EVIDENCE_IMAGE",
            f"Donation image {image_id} has invalid metadata for revision {revision}",
        )

    file_path = _resolve_evidence_image_path(
        str(img["storage_key"]),
        image_id,
        inventory_service=inventory_service,
        upload_dir_override=upload_dir_override,
    )

    try:
        raw_bytes = file_path.read_bytes()
    except OSError as exc:
        raise ReviewError(
            422,
            "MISSING_EVIDENCE_IMAGE_FILE",
            f"Cannot read evidence image {image_id} from trusted storage",
        ) from exc

    if len(raw_bytes) != int(img["byte_size"]):
        raise ReviewError(
            422,
            "CORRUPT_EVIDENCE_IMAGE",
            f"Image {image_id} size mismatch: on-disk {len(raw_bytes)} != recorded {img['byte_size']}",
        )
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if actual_sha != str(img["sha256"]).lower():
        raise ReviewError(
            422,
            "CORRUPT_EVIDENCE_IMAGE",
            f"Image {image_id} SHA-256 mismatch on disk",
        )
    _decode_and_verify_image_bytes(str(img["mime_type"]), raw_bytes, image_id)


def audit_approved_donation_evidence_readonly(
    conn: sqlite3.Connection,
    *,
    inventory_service: Any = None,
    upload_dir_override: Path | None = None,
) -> list[str]:
    """Read-only evidence audit for persisted donation_images of APPROVED forms (G6-07)."""
    issues: list[str] = []
    rows = conn.execute(
        "SELECT di.id, di.revision, di.storage_key, di.mime_type, di.byte_size, di.sha256 "
        "FROM donation_images di "
        "JOIN donation_lines dl ON dl.id = di.donation_line_id "
        "JOIN donation_forms df ON df.id = dl.donation_id "
        "WHERE df.status = 'APPROVED' AND di.revision = df.revision "
        "ORDER BY di.id"
    ).fetchall()
    for row in rows:
        try:
            _verify_evidence_image_on_disk(
                row,
                int(row["revision"]),
                inventory_service=inventory_service,
                upload_dir_override=upload_dir_override,
            )
        except ReviewError as exc:
            issues.append(f"Approved evidence image {row['id']} invalid ({exc.code}): {exc.message}")
    return issues


def _vn_now(clock: Callable[[], datetime] | None = None) -> datetime:
    if clock is not None:
        dt = clock()
        return dt.astimezone(VN_TZ) if dt.tzinfo is not None else dt.replace(tzinfo=VN_TZ)
    return datetime.now(VN_TZ)


def _vn_period_now(clock: Callable[[], datetime] | None = None) -> str:
    return _vn_now(clock).strftime("%Y-%m")


def _write_audit(
    conn: sqlite3.Connection,
    *,
    actor_id: int,
    entity_type: str,
    entity_id: int,
    event: str,
    detail: dict[str, Any],
) -> None:
    conn.execute(
        "INSERT INTO audit_events(actor_id, entity_type, entity_id, event, detail_json, created_at) "
        "VALUES(?, ?, ?, ?, ?, ?)",
        (actor_id, entity_type, entity_id, event, json.dumps(detail, ensure_ascii=False), utc()),
    )


def _read_setting(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    return json.loads(row["value_json"])


class LocalInventoryPortAdapter:
    """Explicit test-only fallback for G3 ``InventoryService``. Never wired automatically in production."""

    def create_approved_lots(
        self,
        conn: sqlite3.Connection,
        donation_id: int,
        payload: DonationReviewIn,
    ) -> list[int]:
        now = utc()
        created_ids: list[int] = []
        for lot in payload.lots:
            cur = conn.execute(
                "INSERT INTO inventory_lots("
                "donation_line_id, item_type_id, subtype, attributes_json, condition, "
                "expiry_date, approved_quantity, created_at, updated_at"
                ") VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    lot.donation_line_id,
                    lot.item_type_id,
                    lot.subtype,
                    json.dumps(lot.attributes, ensure_ascii=False),
                    lot.condition,
                    lot.expiry_date,
                    lot.quantity,
                    now,
                    now,
                ),
            )
            assert cur.lastrowid is not None
            created_ids.append(int(cur.lastrowid))
        return created_ids


class LocalRequestPortAdapter:
    """Explicit test-only fallback for G4 ``RequestService`` matching G4 item-quantity semantics."""

    def __init__(self, *, clock: Callable[[], datetime] | None = None) -> None:
        self.clock = clock

    def hold_tokens(self, conn: sqlite3.Connection, request_id: int) -> None:
        raise NotImplementedError("Token holding belongs to G4 submission workflow")

    def enter_queue(self, conn: sqlite3.Connection, request_id: int, decision: ReviewIn) -> None:
        line_rows = conn.execute(
            "SELECT id, quantity, token_cost FROM request_lines WHERE request_id = ? ORDER BY id",
            (request_id,),
        ).fetchall()
        for row in line_rows:
            required = int(row["quantity"]) * int(row["token_cost"])
            held_row = conn.execute(
                "SELECT held FROM v_token_held WHERE request_line_id = ?",
                (row["id"],),
            ).fetchone()
            held = int(held_row["held"]) if held_row else 0
            if held != required:
                code = "INSUFFICIENT_TOKEN_HOLD" if held < required else "EXCESS_TOKEN_HOLD"
                raise ReviewError(
                    409,
                    code,
                    f"Request line {row['id']} holds {held} tokens, exact required is {required}",
                )

        now = utc()
        conn.execute(
            "UPDATE request_lines SET approved_quantity = quantity, updated_at = ? "
            "WHERE request_id = ?",
            (now, request_id),
        )
        conn.execute(
            "UPDATE request_forms SET status = 'APPROVED', approved_at = ?, updated_at = ? "
            "WHERE id = ?",
            (now, now, request_id),
        )

    def settle_tokens(
        self,
        conn: sqlite3.Connection,
        request_line_id: int,
        received: int,
        event_key: str,
    ) -> None:
        """Consume tokens for ``received`` item units (multiplied by locked token_cost)."""
        if received <= 0:
            raise ReviewError(422, "INVALID_SETTLE_QUANTITY", "Settled received quantity must be positive")
        line = conn.execute(
            "SELECT token_cost FROM request_lines WHERE id = ?",
            (request_line_id,),
        ).fetchone()
        if line is None:
            raise ReviewError(404, "REQUEST_LINE_NOT_FOUND", f"Request line {request_line_id} not found")

        required_tokens = received * int(line["token_cost"])
        existing = conn.execute(
            "SELECT request_line_id, kind, amount FROM token_events WHERE event_key = ?",
            (event_key,),
        ).fetchone()
        if existing is not None:
            if (
                int(existing["request_line_id"]) == request_line_id
                and existing["kind"] == "CONSUME"
                and int(existing["amount"]) == required_tokens
            ):
                return
            raise ReviewError(409, "EVENT_KEY_CONFLICT", f"Conflicting token event_key {event_key}")

        held_row = conn.execute(
            "SELECT held FROM v_token_held WHERE request_line_id = ?",
            (request_line_id,),
        ).fetchone()
        held = int(held_row["held"]) if held_row else 0
        if held < required_tokens:
            raise ReviewError(
                409,
                "INSUFFICIENT_TOKEN_HOLD",
                f"Cannot settle {required_tokens} tokens on request line {request_line_id}; only {held} held",
            )

        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
            "VALUES(?, 'CONSUME', ?, ?, ?, ?)",
            (request_line_id, required_tokens, event_key, _vn_period_now(self.clock), utc()),
        )

    def release_tokens(
        self,
        conn: sqlite3.Connection,
        request_line_id: int,
        quantity: int,
        event_key: str,
    ) -> None:
        """Release tokens for ``quantity`` item units (aligned with G4 RequestService)."""
        if quantity <= 0:
            raise ReviewError(422, "INVALID_RELEASE_QUANTITY", "Released item quantity must be positive")
        line = conn.execute(
            "SELECT token_cost FROM request_lines WHERE id = ?",
            (request_line_id,),
        ).fetchone()
        if line is None:
            raise ReviewError(404, "REQUEST_LINE_NOT_FOUND", f"Request line {request_line_id} not found")

        release_amount = quantity * int(line["token_cost"])
        existing = conn.execute(
            "SELECT request_line_id, kind, amount FROM token_events WHERE event_key = ?",
            (event_key,),
        ).fetchone()
        if existing is not None:
            if (
                int(existing["request_line_id"]) == request_line_id
                and existing["kind"] == "RELEASE"
                and int(existing["amount"]) == release_amount
            ):
                return
            raise ReviewError(409, "EVENT_KEY_CONFLICT", f"Conflicting token event_key {event_key}")

        held_row = conn.execute(
            "SELECT held FROM v_token_held WHERE request_line_id = ?",
            (request_line_id,),
        ).fetchone()
        held = int(held_row["held"]) if held_row else 0
        if held < release_amount:
            raise ReviewError(
                409,
                "INSUFFICIENT_TOKEN_HOLD",
                f"Cannot release {release_amount} tokens ({quantity} units) on request line {request_line_id}; only {held} held",
            )

        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
            "VALUES(?, 'RELEASE', ?, ?, ?, ?)",
            (request_line_id, release_amount, event_key, _vn_period_now(self.clock), utc()),
        )


def _load_donation_out(conn: sqlite3.Connection, form_id: int) -> DonationOut:
    form = conn.execute("SELECT * FROM donation_forms WHERE id = ?", (form_id,)).fetchone()
    if form is None:
        raise ReviewError(404, "DONATION_NOT_FOUND", f"Donation form {form_id} not found")
    rows = conn.execute(
        "SELECT * FROM donation_lines WHERE donation_id = ? ORDER BY line_order, id",
        (form_id,),
    ).fetchall()
    lines: list[DonationLineOut] = []
    for row in rows:
        img_rows = conn.execute(
            "SELECT id FROM donation_images WHERE donation_line_id = ? AND revision = ? ORDER BY id",
            (row["id"], form["revision"]),
        ).fetchall()
        lines.append(
            DonationLineOut(
                id=int(row["id"]),
                line_order=int(row["line_order"]),
                item_type_id=row["item_type_id"],
                subtype=row["subtype"],
                attributes=json.loads(row["attributes_json"]),
                quantity=int(row["quantity"]),
                condition=row["condition"],
                expiry_date=row["expiry_date"],
                approved_quantity=int(row["approved_quantity"]),
                image_ids=[int(r["id"]) for r in img_rows],
            )
        )
    return DonationOut(
        id=int(form["id"]),
        status=form["status"],
        revision=int(form["revision"]),
        created_at=form["created_at"],
        updated_at=form["updated_at"],
        approved_at=form["approved_at"],
        lines=lines,
    )


def _load_request_out(conn: sqlite3.Connection, form_id: int) -> RequestOut:
    form = conn.execute("SELECT * FROM request_forms WHERE id = ?", (form_id,)).fetchone()
    if form is None:
        raise ReviewError(404, "REQUEST_NOT_FOUND", f"Request form {form_id} not found")
    rows = conn.execute(
        "SELECT * FROM v_request_quantities WHERE request_id = ? ORDER BY line_order, id",
        (form_id,),
    ).fetchall()
    lines = [
        RequestLineOut(
            id=int(row["id"]),
            line_order=int(row["line_order"]),
            item_type_id=row["item_type_id"],
            subtype=row["subtype"],
            requirements=json.loads(row["requirements_json"]),
            quantity=int(row["quantity"]),
            min_condition=row["min_condition"],
            approved_quantity=int(row["approved_quantity"]),
            token_cost=int(row["token_cost"]),
            reserved_quantity=int(row["reserved_quantity"]),
            received_quantity=int(row["received_quantity"]),
            remaining_quantity=int(row["remaining_quantity"]),
        )
        for row in rows
    ]
    return RequestOut(
        id=int(form["id"]),
        purpose=form["purpose"],
        status=form["status"],
        revision=int(form["revision"]),
        created_at=form["created_at"],
        updated_at=form["updated_at"],
        approved_at=form["approved_at"],
        lines=lines,
    )


class ReviewService:
    """Orchestrates Admin mandatory Donor review and Recipient exception review."""

    def __init__(
        self,
        inventory_service: InventoryService | None = None,
        request_service: RequestService | None = None,
        *,
        strict_ports: bool = False,
        clock: Callable[[], datetime] | None = None,
        upload_dir: Path | str | None = None,
        db_factory: Callable[..., Any] | None = None,
        phase2_policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
    ) -> None:
        if strict_ports and (inventory_service is None or request_service is None):
            raise RuntimeError("Real G3 InventoryService and G4 RequestService are required when strict_ports=True")
        self.clock = clock
        self.upload_dir: Path | None = Path(upload_dir) if upload_dir is not None else None
        # R5-06: never silently fall back to LocalInventoryPortAdapter for operational stock creation
        self.inventory_service: InventoryService | None = inventory_service
        self.request_service: RequestService = request_service or LocalRequestPortAdapter(clock=clock)
        self._db_factory: Callable[..., Any] = db_factory or get_db
        self._phase2_policy_loader: Callable[[sqlite3.Connection], Any] | None = phase2_policy_loader

    def _now_utc(self) -> str:
        if self.clock is None:
            return utc()
        dt = self.clock()
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    @staticmethod
    def _verify_phase2_review_policy(
        conn: sqlite3.Connection,
        effective_loader: Callable[[sqlite3.Connection], Any] | None,
    ) -> Any:
        """Fail closed on V4 databases unless a trusted server policy_loader verifies ACTIVE + G5Policy (R2-01)."""
        db_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if db_version == SCHEMA_VERSION and effective_loader is None:
            return None

        from app.v3.phase2 import SCHEMA_VERSION as PHASE2_SCHEMA_VERSION
        from app.v3.phase2.db_phase2 import verify_phase2_active
        from app.v3.phase2.errors import Phase2Error

        if db_version != PHASE2_SCHEMA_VERSION or effective_loader is None:
            raise ReviewError(
                409,
                "PHASE2_POLICY_UNSIGNED",
                "Phase 2 review requires an ACTIVE V4 database and a trusted server policy loader",
            )
        try:
            verified_env = verify_phase2_active(conn, policy_loader=effective_loader)
        except Phase2Error as exc:
            mapped_status = (
                409
                if exc.code
                in (
                    "PHASE2_POLICY_NOT_ACTIVE",
                    "PHASE2_POLICY_UNSIGNED",
                    "PHASE2_POLICY_INVALID",
                    "PHASE2_POLICY_MISMATCH",
                    "PHASE2_POLICY_LOADER_FAILED",
                )
                else exc.status_code
            )
            raise ReviewError(mapped_status, exc.code, exc.message) from exc
        return verified_env["g5_policy"]

    # ------------------------------------------------------------------
    # G6-01 & G6-02: Donor reviews
    # ------------------------------------------------------------------
    def list_donation_reviews(self) -> list[DonationOut]:
        with self._db_factory() as conn:
            rows = conn.execute(
                "SELECT id FROM donation_forms "
                "WHERE status IN ('PENDING_REVIEW', 'NEEDS_REVIEW') "
                "ORDER BY CASE status WHEN 'PENDING_REVIEW' THEN 0 ELSE 1 END, created_at, id"
            ).fetchall()
            return [_load_donation_out(conn, int(r["id"])) for r in rows]

    def get_donation_detail(self, form_id: int) -> DonationOut:
        with self._db_factory() as conn:
            return _load_donation_out(conn, form_id)

    def review_donation(
        self,
        form_id: int,
        payload: DonationReviewIn,
        *,
        admin_id: int,
        phase2_policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
    ) -> DonationOut:
        effective_loader = phase2_policy_loader or self._phase2_policy_loader
        with self._db_factory(write=True) as conn:
            admin_row = conn.execute(
                "SELECT 1 FROM users WHERE id = ? AND role = 'ADMIN' AND active = 1",
                (admin_id,),
            ).fetchone()
            if admin_row is None:
                raise ReviewError(403, "ROLE_NOT_PERMITTED", "Active ADMIN actor is required for donation review")

            g5_phase2_policy = self._verify_phase2_review_policy(conn, effective_loader)

            form = conn.execute("SELECT * FROM donation_forms WHERE id = ?", (form_id,)).fetchone()
            if form is None:
                raise ReviewError(404, "DONATION_NOT_FOUND", f"Donation form {form_id} not found")

            if form["status"] != "PENDING_REVIEW":
                raise ReviewError(
                    409,
                    "DONATION_NOT_REVIEWABLE",
                    f"Donation form {form_id} has status {form['status']!r}, expected 'PENDING_REVIEW'",
                )

            if int(form["revision"]) != payload.revision:
                raise ReviewError(
                    409,
                    "REVISION_MISMATCH",
                    f"Form revision is {form['revision']}, payload specified {payload.revision}",
                )

            existing_final = conn.execute(
                "SELECT id FROM review_records "
                "WHERE donation_id = ? AND revision = ? AND decision IN ('APPROVED', 'REJECTED')",
                (form_id, payload.revision),
            ).fetchone()
            if existing_final is not None:
                raise ReviewError(409, "DUPLICATE_FINAL_REVIEW", "Final review already recorded for this revision")

            assessment = conn.execute(
                "SELECT * FROM ai_assessments "
                "WHERE donation_id = ? AND revision = ? ORDER BY id DESC LIMIT 1",
                (form_id, payload.revision),
            ).fetchone()
            if assessment is None:
                raise ReviewError(
                    409,
                    "AI_ASSESSMENT_REQUIRED",
                    "No AI assessment recorded for the current revision",
                )

            reason = payload.reason.strip()
            now = self._now_utc()

            if payload.decision in ("NEEDS_REVIEW", "REJECTED"):
                if payload.lots:
                    raise ReviewError(
                        422,
                        "LOTS_NOT_ALLOWED",
                        f"Cannot specify lots when decision is {payload.decision}",
                    )
                if not reason:
                    raise ReviewError(422, "REASON_REQUIRED", "A non-empty reason is required")

                conn.execute(
                    "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
                    "VALUES(?, ?, ?, 'ADMIN', ?, ?, ?)",
                    (form_id, payload.revision, admin_id, payload.decision, reason, now),
                )
                conn.execute(
                    "UPDATE donation_forms SET status = ?, updated_at = ? WHERE id = ?",
                    (payload.decision, now, form_id),
                )
                _write_audit(
                    conn,
                    actor_id=admin_id,
                    entity_type="donation_form",
                    entity_id=form_id,
                    event=f"DONATION_REVIEW_{payload.decision}",
                    detail={"revision": payload.revision, "reason": reason},
                )
                return _load_donation_out(conn, form_id)

            # Decision == APPROVED
            if assessment["status"] == "UNAVAILABLE" and not reason:
                raise ReviewError(
                    422,
                    "MANUAL_REASON_REQUIRED",
                    "Explicit reason is required when approving under UNAVAILABLE AI assessment",
                )

            line_rows = conn.execute(
                "SELECT * FROM donation_lines WHERE donation_id = ? ORDER BY line_order, id",
                (form_id,),
            ).fetchall()
            lines_by_id = {int(r["id"]): r for r in line_rows}

            # Phase 2 G6-01 / G6-P0-04 count gate: verify full canonical line_snapshot_json,
            # quantity bounds, timestamp ordering, and ADMIN actor provenance for every current line.
            from app.v3.phase2.intake_gate import CountGateError, verify_form_counts_for_approval

            try:
                counted_by_line = verify_form_counts_for_approval(
                    conn,
                    form_id=form_id,
                    revision=payload.revision,
                    lines_by_id=lines_by_id,
                    approval_now_utc=now,
                )
            except CountGateError as exc:
                raise ReviewError(exc.status_code, exc.code, exc.message) from exc

            if not payload.lots:
                raise ReviewError(422, "LOTS_REQUIRED", "At least one approved lot is required for approval")

            try:
                min_expiry_days = read_intake_expiry_days(conn)
            except (ValueError, TypeError) as exc:
                raise ReviewError(409, "INVALID_POLICY_CONFIG", "Invalid min_expiry_days configuration") from exc
            today_vn = _vn_now(self.clock).date()

            qty_by_line: dict[int, int] = {}
            for idx, lot in enumerate(payload.lots):
                src = lines_by_id.get(lot.donation_line_id)
                if src is None:
                    raise ReviewError(
                        422,
                        "INVALID_DONATION_LINE",
                        f"Lot references donation_line_id={lot.donation_line_id} not belonging to form {form_id}",
                    )
                if src["condition"] == "UNUSABLE":
                    raise ReviewError(
                        422,
                        "UNUSABLE_SOURCE_LINE",
                        f"Cannot approve lots from UNUSABLE donation line {lot.donation_line_id}",
                    )
                if CONDITION_RANK[lot.condition] > CONDITION_RANK[src["condition"]]:
                    raise ReviewError(
                        422,
                        "CONDITION_UPGRADE_NOT_ALLOWED",
                        f"Cannot upgrade lot condition from {src['condition']} to {lot.condition} on line {lot.donation_line_id}",
                    )
                if lot.item_type_id != src["item_type_id"]:
                    raise ReviewError(
                        422,
                        "CANONICAL_TYPE_MISMATCH",
                        f"Lot item_type_id {lot.item_type_id!r} != source line {src['item_type_id']!r}",
                    )

                if lot.condition != src['condition']:
                    raise ReviewError(422, 'LOT_CONDITION_MISMATCH', 'Lot condition must match current donation line; request revision instead')
                if lot.subtype != src['subtype'] or lot.attributes != json.loads(src['attributes_json']) or lot.expiry_date != src['expiry_date']:
                    raise ReviewError(422, 'LOT_SOURCE_MISMATCH', 'Lot subtype, attributes and expiry must match current donation line; request revision instead')

                item_db = conn.execute(
                    "SELECT active FROM item_types WHERE id = ?",
                    (lot.item_type_id,),
                ).fetchone()
                if item_db is None or int(item_db["active"]) != 1:
                    raise ReviewError(
                        422,
                        "INACTIVE_ITEM_TYPE",
                        f"Item type {lot.item_type_id!r} is inactive or missing in catalog",
                    )

                missing = unconfirmed_functional_fields(lot.item_type_id, lot.attributes)
                if missing:
                    raise ReviewError(422, "UNSAFE_FUNCTIONAL_DEFECT", f"Unconfirmed functional fields: {', '.join(missing)}")
                if g5_phase2_policy is not None:
                    from app.v3.phase2.g5 import attribute_violations

                    try:
                        attr_errs = attribute_violations(
                            lot.item_type_id,
                            lot.subtype,
                            lot.attributes,
                            supply=True,
                            policy=g5_phase2_policy,
                        )
                    except Exception as exc:
                        raise ReviewError(
                            422,
                            "ATTRIBUTE_RULE_VIOLATION",
                            f"Lot on line {lot.donation_line_id} failed Phase 2 attribute validation: {exc}",
                        ) from exc
                    if attr_errs:
                        raise ReviewError(
                            422,
                            "ATTRIBUTE_RULE_VIOLATION",
                            f"Lot on line {lot.donation_line_id} violates Phase 2 attribute rules: {', '.join(attr_errs)}",
                        )
                try:
                    check_supply_safety(
                        Supply(
                            lot_id=idx + 1,
                            item_type_id=lot.item_type_id,
                            subtype=lot.subtype,
                            attributes=lot.attributes,
                            condition=lot.condition,
                            expiry_date=lot.expiry_date,
                            quantity=lot.quantity,
                        ),
                        today_vn,
                        min_expiry_days=min_expiry_days,
                    )
                except VerificationError as exc:
                    raise ReviewError(422, exc.code, str(exc)) from exc

                qty_by_line[lot.donation_line_id] = qty_by_line.get(lot.donation_line_id, 0) + lot.quantity

            for line_id, approved_qty in qty_by_line.items():
                src = lines_by_id[line_id]
                if counted_by_line is not None and approved_qty > counted_by_line[line_id]:
                    raise ReviewError(
                        422,
                        "APPROVAL_EXCEEDS_COUNT",
                        f"Approved quantity {approved_qty} exceeds counted quantity {counted_by_line[line_id]} for line {line_id}",
                    )
                if approved_qty > int(src["quantity"]):
                    raise ReviewError(
                        422,
                        "APPROVED_EXCEEDS_QUANTITY",
                        f"Approved quantity {approved_qty} exceeds line {line_id} quantity {src['quantity']}",
                    )
                img_rows = conn.execute(
                    "SELECT id, storage_key, mime_type, byte_size, sha256 "
                    "FROM donation_images WHERE donation_line_id = ? AND revision = ?",
                    (line_id, payload.revision),
                ).fetchall()
                if not img_rows:
                    raise ReviewError(
                        422,
                        "CURRENT_REVISION_IMAGE_REQUIRED",
                        f"Donation line {line_id} has no evidence image for revision {payload.revision}",
                    )
                for img in img_rows:
                    _verify_evidence_image_on_disk(
                        img,
                        payload.revision,
                        inventory_service=self.inventory_service,
                        upload_dir_override=self.upload_dir,
                    )

            # R5-06: fail closed if real G3 InventoryService is not wired (zero stock created)
            if self.inventory_service is None:
                raise ReviewError(
                    503,
                    "INVENTORY_SERVICE_UNAVAILABLE",
                    "Real G3 InventoryService is not configured; operational Donor approval is disabled",
                )

            # R2-06 (G6 fail-closed): refuse approval when a line's catalog item changed since the draft was
            # reviewed. Checked before any write, so the approval transaction rolls back cleanly.
            if not read_catalog_sync_status(conn)["definition_in_sync"]:
                raise ReviewError(409, "CATALOG_CHANGED", "Canonical item definitions out of sync")
            for src_line in lines_by_id.values():
                drift = catalog_drift(conn, src_line["item_type_id"])
                if drift:
                    raise ReviewError(409, "CATALOG_CHANGED", f"Line {src_line['id']}: {drift}")
            conn.execute(
                "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
                "VALUES(?, ?, ?, 'ADMIN', 'APPROVED', ?, ?)",
                (form_id, payload.revision, admin_id, reason, now),
            )
            for line_id in lines_by_id:
                conn.execute(
                    "UPDATE donation_lines SET approved_quantity = ?, updated_at = ? WHERE id = ?",
                    (qty_by_line.get(line_id, 0), now, line_id),
                )
            conn.execute(
                "UPDATE donation_forms SET status = 'APPROVED', approved_at = ?, updated_at = ? WHERE id = ?",
                (now, now, form_id),
            )

            try:
                created_lot_ids = self.inventory_service.create_approved_lots(conn, form_id, payload)
            except Exception as exc:
                mapped = translate_port_error(exc, "INVENTORY_PORT_ERROR")
                if mapped is not None:
                    raise mapped from exc
                raise

            if len(created_lot_ids) != len(payload.lots):
                raise ReviewError(
                    500,
                    "LOT_CREATION_COUNT_MISMATCH",
                    f"Expected {len(payload.lots)} lots created, got {len(created_lot_ids)}",
                )

            for line_id, expected_qty in qty_by_line.items():
                actual_row = conn.execute(
                    "SELECT coalesce(sum(approved_quantity), 0) AS total "
                    "FROM inventory_lots WHERE donation_line_id = ?",
                    (line_id,),
                ).fetchone()
                if int(actual_row["total"]) != expected_qty:
                    raise ReviewError(
                        500,
                        "LOT_TOTAL_MISMATCH",
                        f"Lot sum {actual_row['total']} != approved_quantity {expected_qty} for line {line_id}",
                    )
            for lid in created_lot_ids:
                lot_db = conn.execute(
                    "SELECT donation_line_id, approved_quantity FROM inventory_lots WHERE id = ?",
                    (lid,),
                ).fetchone()
                if lot_db is None or int(lot_db["donation_line_id"]) not in lines_by_id:
                    raise ReviewError(
                        500,
                        "LOT_PROVENANCE_MISMATCH",
                        f"Created lot {lid} does not belong to donation form {form_id}",
                    )

            _write_audit(
                conn,
                actor_id=admin_id,
                entity_type="donation_form",
                entity_id=form_id,
                event="DONATION_REVIEW_APPROVED",
                detail={
                    "revision": payload.revision,
                    "reason": reason,
                    "lot_ids": created_lot_ids,
                    "approved_by_line": qty_by_line,
                },
            )
            return _load_donation_out(conn, form_id)

    # ------------------------------------------------------------------
    # G6-03: Recipient exception reviews
    # ------------------------------------------------------------------
    def list_request_reviews(self) -> list[RequestOut]:
        with self._db_factory() as conn:
            rows = conn.execute(
                "SELECT id FROM request_forms WHERE status = 'NEEDS_REVIEW' ORDER BY created_at, id"
            ).fetchall()
            return [_load_request_out(conn, int(r["id"])) for r in rows]

    def get_request_detail(self, form_id: int) -> RequestOut:
        with self._db_factory() as conn:
            return _load_request_out(conn, form_id)

    @staticmethod
    def _load_known_token_policy_versions(conn: sqlite3.Connection) -> set[int]:
        """Match G4 token_service: active integer policy_version (default 1) + known_token_policy_versions."""
        active_ver = _read_setting(conn, "policy_version", 1)
        if type(active_ver) is not int or active_ver <= 0:
            raise ReviewError(409, "INVALID_TOKEN_POLICY", "Token policy policy_version must be a positive integer")
        known: set[int] = {active_ver}
        raw_known = _read_setting(conn, "known_token_policy_versions", None)
        if raw_known is not None:
            if not isinstance(raw_known, list) or not raw_known or any(type(v) is not int or v <= 0 for v in raw_known):
                raise ReviewError(409, "INVALID_TOKEN_POLICY", "Invalid known_token_policy_versions configuration")
            known.update(raw_known)
        return known

    @classmethod
    def _has_valid_cost_provenance(
        cls,
        conn: sqlite3.Connection,
        form_id: int,
        revision: int,
        line_rows: list[sqlite3.Row],
        line_id: int,
        locked_cost: int,
    ) -> bool:
        """Verify server-owned TOKEN_COST_LOCKED provenance aligned with G4 token_service."""
        known_versions = cls._load_known_token_policy_versions(conn)
        expected_keys = {str(int(r["id"])) for r in line_rows}
        row = conn.execute(
            "SELECT detail_json FROM audit_events "
            "WHERE entity_type = 'request_form' AND entity_id = ? AND event = 'TOKEN_COST_LOCKED' "
            "ORDER BY id DESC LIMIT 1",
            (form_id,),
        ).fetchone()
        if row is None:
            return False
        try:
            detail = json.loads(row["detail_json"])
        except Exception:
            return False
        if not isinstance(detail, dict):
            return False
        locked_ver = detail.get("policy_version")
        locked_costs = detail.get("line_costs")
        return (
            detail.get("revision") == revision
            and type(locked_ver) is int
            and locked_ver in known_versions
            and isinstance(locked_costs, dict)
            and set(locked_costs.keys()) == expected_keys
            and locked_costs.get(str(line_id)) == locked_cost
        )

    def _call_g4_precheck(self, conn: sqlite3.Connection, form_id: int, revision: int) -> None:
        """Invoke real G4 RequestService precheck hook if exposed."""
        for attr in ("validate_request_ready_for_approval", "validate_for_manual_approval"):
            fn = getattr(self.request_service, attr, None)
            if callable(fn):
                try:
                    sig = inspect.signature(fn)
                    params = [
                        p
                        for p in sig.parameters.values()
                        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                    ]
                    if len(params) >= 3:
                        fn(conn, form_id, revision)
                    else:
                        fn(conn, form_id)
                except Exception as exc:
                    mapped = translate_port_error(exc, "REQUEST_PRECHECK_ERROR")
                    if mapped is not None:
                        raise mapped from exc
                    raise
                return

    def _validate_recipient_quota_and_holds(
        self,
        conn: sqlite3.Connection,
        form: sqlite3.Row,
        line_rows: list[sqlite3.Row],
    ) -> None:
        """Fail-closed validation of policy, cost provenance, exact holds, allowance, and ledger-based family caps."""
        if not read_catalog_sync_status(conn)["definition_in_sync"]:
            raise ReviewError(409, "CATALOG_DRIFT", "Canonical item definitions out of sync")
        policy_status = _read_setting(conn, "policy_status", "DRAFT")
        if policy_status != "ACTIVE":
            raise ReviewError(
                409,
                "POLICY_NOT_ACTIVE",
                f"Cannot approve recipient request while token policy_status is {policy_status!r}",
            )

        monthly_allowance = _read_setting(conn, "monthly_tokens", None)
        if type(monthly_allowance) is not int or monthly_allowance < 0:
            raise ReviewError(
                409,
                "INVALID_TOKEN_POLICY",
                "Token policy monthly_tokens is missing or invalid",
            )

        family_caps = _read_setting(conn, "family_caps", None)
        if family_caps is None or not isinstance(family_caps, dict):
            raise ReviewError(409, "INVALID_TOKEN_POLICY", "Token policy family_caps is missing or invalid")
        for fam, cap in family_caps.items():
            if fam not in KNOWN_FAMILIES:
                raise ReviewError(409, "INVALID_TOKEN_POLICY", f"Unknown family {fam!r} in family_caps")
            if type(cap) is not int or cap < 0:
                raise ReviewError(409, "INVALID_TOKEN_POLICY", f"Invalid cap {cap!r} for family {fam!r}")

        recipient_id = int(form["recipient_id"])
        form_id = int(form["id"])
        revision = int(form["revision"])
        total_required_tokens = 0

        for row in line_rows:
            line_id = int(row["id"])
            item_type_id = row["item_type_id"]

            if int(row["cancelled_quantity"]) != 0 or int(row["approved_quantity"]) != 0:
                raise ReviewError(
                    409,
                    "INCONSISTENT_LINE_STATE",
                    f"Request line {line_id} has prior approved/cancelled quantities before approval",
                )
            existing_comm = conn.execute(
                "SELECT 1 FROM commitments c JOIN allocation_lines al ON al.id = c.allocation_line_id "
                "WHERE al.request_line_id = ? LIMIT 1",
                (line_id,),
            ).fetchone()
            if existing_comm is not None:
                raise ReviewError(
                    409,
                    "INCONSISTENT_LINE_STATE",
                    f"Request line {line_id} already has commitments before approval",
                )

            item_row = conn.execute(
                "SELECT active, token_cost FROM item_types WHERE id = ?",
                (item_type_id,),
            ).fetchone()
            if item_row is None or int(item_row["active"]) != 1:
                raise ReviewError(
                    422,
                    "INACTIVE_ITEM_TYPE",
                    f"Item type {item_type_id!r} is inactive or missing",
                )

            try:
                validate_request_requirements(
                    item_type_id,
                    row["subtype"],
                    json.loads(row["requirements_json"]),
                )
            except ValueError as exc:
                raise ReviewError(
                    422,
                    "INVALID_REQUEST_LINE",
                    f"Request line {line_id} failed hard validation: {exc}",
                ) from exc

            qty = int(row["quantity"])
            cost = int(row["token_cost"])
            catalog_cost = int(item_row["token_cost"])
            if cost <= 0:
                raise ReviewError(422, "INVALID_TOKEN_COST", f"Request line {line_id} has invalid token_cost {cost}")

            if cost != catalog_cost and not self._has_valid_cost_provenance(
                conn, form_id, revision, line_rows, line_id, cost
            ):
                raise ReviewError(
                    409,
                    "TOKEN_COST_PROVENANCE_UNVERIFIED",
                    f"Request line {line_id} token_cost={cost} differs from catalog cost={catalog_cost} without locked version provenance",
                )

            required_hold = qty * cost
            total_required_tokens += required_hold

            held_view_row = conn.execute(
                "SELECT held FROM v_token_held WHERE request_line_id = ?",
                (line_id,),
            ).fetchone()
            held_raw_row = conn.execute(
                "SELECT coalesce(sum(CASE kind WHEN 'HOLD' THEN amount ELSE -amount END), 0) AS raw_held "
                "FROM token_events WHERE request_line_id = ?",
                (line_id,),
            ).fetchone()
            held = int(held_view_row["held"]) if held_view_row else 0
            raw_held = int(held_raw_row["raw_held"]) if held_raw_row else 0
            if held != raw_held or held != required_hold:
                code = "INSUFFICIENT_TOKEN_HOLD" if held < required_hold else "EXCESS_TOKEN_HOLD"
                raise ReviewError(
                    409,
                    code,
                    f"Request line {line_id} holds {held} (raw {raw_held}) tokens; exact required is {required_hold} ({qty} x {cost})",
                )

        current_period = _vn_period_now(self.clock)
        total_held_row = conn.execute(
            "SELECT coalesce(sum(held), 0) AS total_held FROM v_token_held WHERE recipient_id = ?",
            (recipient_id,),
        ).fetchone()
        total_held = int(total_held_row["total_held"]) if total_held_row else 0

        total_used_row = conn.execute(
            "SELECT coalesce(sum(e.amount), 0) AS total_used "
            "FROM token_events e "
            "JOIN request_lines ql ON ql.id = e.request_line_id "
            "JOIN request_forms rf ON rf.id = ql.request_id "
            "WHERE rf.recipient_id = ? AND e.kind = 'CONSUME' AND e.period = ?",
            (recipient_id, current_period),
        ).fetchone()
        total_used = int(total_used_row["total_used"]) if total_used_row else 0

        if total_held + total_used > monthly_allowance or total_required_tokens > monthly_allowance:
            raise ReviewError(
                409,
                "QUOTA_EXCEEDED",
                f"Recipient {recipient_id} token commitment ({total_held + total_used}) exceeds allowance ({monthly_allowance})",
            )

        # Ledger-based family_caps check aligned 1:1 with G4 token_service._check_family_caps
        if family_caps:
            fam_counts: dict[str, int] = {}
            held_rows = conn.execute(
                "SELECT l.item_type_id, l.token_cost, h.held "
                "FROM v_token_held h "
                "JOIN request_lines l ON l.id = h.request_line_id "
                "WHERE h.recipient_id = ? AND h.held > 0",
                (recipient_id,),
            ).fetchall()
            for hrow in held_rows:
                item_spec = BY_ID.get(hrow["item_type_id"])
                if item_spec is None:
                    raise ReviewError(409, "INVALID_TOKEN_HOLD", f"Unknown item_type_id {hrow['item_type_id']!r} in held ledger")
                h_cost = int(hrow["token_cost"])
                h_val = int(hrow["held"])
                if h_cost <= 0 or h_val % h_cost != 0:
                    raise ReviewError(409, "INVALID_TOKEN_HOLD", "Held token ledger not divisible by token_cost")
                fam = item_spec["family"]
                fam_counts[fam] = fam_counts.get(fam, 0) + (h_val // h_cost)

            consumed_rows = conn.execute(
                "SELECT l.item_type_id, l.token_cost, coalesce(sum(e.amount), 0) AS consumed "
                "FROM token_events e "
                "JOIN request_lines l ON l.id = e.request_line_id "
                "JOIN request_forms f ON f.id = l.request_id "
                "WHERE f.recipient_id = ? AND e.kind = 'CONSUME' AND e.period = ? "
                "GROUP BY l.id",
                (recipient_id, current_period),
            ).fetchall()
            for crow in consumed_rows:
                c_val = int(crow["consumed"])
                if c_val > 0:
                    item_spec = BY_ID.get(crow["item_type_id"])
                    if item_spec is None:
                        raise ReviewError(409, "INVALID_TOKEN_LEDGER", f"Unknown item_type_id {crow['item_type_id']!r} in consumed ledger")
                    c_cost = int(crow["token_cost"])
                    if c_cost <= 0 or c_val % c_cost != 0:
                        raise ReviewError(409, "INVALID_TOKEN_LEDGER", "Consumed token ledger not divisible by token_cost")
                    fam = item_spec["family"]
                    fam_counts[fam] = fam_counts.get(fam, 0) + (c_val // c_cost)

            for fam, cap in family_caps.items():
                if fam_counts.get(fam, 0) > cap:
                    raise ReviewError(
                        409,
                        "FAMILY_CAP_EXCEEDED",
                        f"Family {fam!r} quantity ({fam_counts[fam]}) exceeds cap {cap} for recipient {recipient_id}",
                    )

        self._call_g4_precheck(conn, form_id, revision)

    def review_request(
        self,
        form_id: int,
        payload: ReviewIn,
        *,
        admin_id: int,
        phase2_policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
    ) -> RequestOut:
        effective_loader = phase2_policy_loader or self._phase2_policy_loader
        with self._db_factory(write=True) as conn:
            admin_row = conn.execute(
                "SELECT 1 FROM users WHERE id = ? AND role = 'ADMIN' AND active = 1",
                (admin_id,),
            ).fetchone()
            if admin_row is None:
                raise ReviewError(403, "ROLE_NOT_PERMITTED", "Active ADMIN actor is required for request review")

            g5_phase2_policy = self._verify_phase2_review_policy(conn, effective_loader)

            form = conn.execute("SELECT * FROM request_forms WHERE id = ?", (form_id,)).fetchone()
            if form is None:
                raise ReviewError(404, "REQUEST_NOT_FOUND", f"Request form {form_id} not found")

            if form["status"] != "NEEDS_REVIEW":
                raise ReviewError(
                    409,
                    "REQUEST_NOT_IN_EXCEPTION_REVIEW",
                    f"Request form {form_id} has status {form['status']!r}, expected 'NEEDS_REVIEW'",
                )

            if int(form["revision"]) != payload.revision:
                raise ReviewError(
                    409,
                    "REVISION_MISMATCH",
                    f"Form revision is {form['revision']}, payload specified {payload.revision}",
                )

            existing_final = conn.execute(
                "SELECT id FROM review_records "
                "WHERE request_id = ? AND revision = ? AND decision IN ('APPROVED', 'REJECTED')",
                (form_id, payload.revision),
            ).fetchone()
            if existing_final is not None:
                raise ReviewError(409, "DUPLICATE_FINAL_REVIEW", "Final review already recorded for this revision")

            reason = payload.reason.strip()
            now = self._now_utc()

            if payload.decision == "NEEDS_REVIEW":
                if not reason:
                    raise ReviewError(422, "REASON_REQUIRED", "A non-empty reason is required")
                conn.execute(
                    "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
                    "VALUES(?, ?, ?, 'ADMIN', 'NEEDS_REVIEW', ?, ?)",
                    (form_id, payload.revision, admin_id, reason, now),
                )
                conn.execute(
                    "UPDATE request_forms SET updated_at = ? WHERE id = ?",
                    (now, form_id),
                )
                _write_audit(
                    conn,
                    actor_id=admin_id,
                    entity_type="request_form",
                    entity_id=form_id,
                    event="REQUEST_REVIEW_NEEDS_REVIEW",
                    detail={"revision": payload.revision, "reason": reason},
                )
                return _load_request_out(conn, form_id)

            line_rows = conn.execute(
                "SELECT * FROM request_lines WHERE request_id = ? ORDER BY line_order, id",
                (form_id,),
            ).fetchall()
            if not line_rows:
                raise ReviewError(422, "EMPTY_REQUEST", f"Request form {form_id} has no lines")

            if payload.decision == "REJECTED":
                if not reason:
                    raise ReviewError(422, "REASON_REQUIRED", "A non-empty reason is required")
                conn.execute(
                    "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
                    "VALUES(?, ?, ?, 'ADMIN', 'REJECTED', ?, ?)",
                    (form_id, payload.revision, admin_id, reason, now),
                )
                conn.execute(
                    "UPDATE request_forms SET status = 'REJECTED', updated_at = ? WHERE id = ?",
                    (now, form_id),
                )
                released: dict[int, int] = {}
                for row in line_rows:
                    line_id = int(row["id"])
                    cost = int(row["token_cost"])
                    held_row = conn.execute(
                        "SELECT held FROM v_token_held WHERE request_line_id = ?",
                        (line_id,),
                    ).fetchone()
                    held = int(held_row["held"]) if held_row else 0
                    if held > 0:
                        if cost <= 0 or held % cost != 0:
                            raise ReviewError(
                                409,
                                "INVALID_TOKEN_HOLD_ALIGNMENT",
                                f"Request line {line_id} held={held} is not a multiple of token_cost={cost}",
                            )
                        release_item_qty = held // cost
                        event_key = f"review-reject:req:{form_id}:r{payload.revision}:line:{line_id}"
                        try:
                            self.request_service.release_tokens(conn, line_id, release_item_qty, event_key)
                        except Exception as exc:
                            mapped = translate_port_error(exc, "REQUEST_PORT_ERROR")
                            if mapped is not None:
                                raise mapped from exc
                            raise

                        te_row = conn.execute(
                            "SELECT request_line_id, kind, amount FROM token_events WHERE event_key = ?",
                            (event_key,),
                        ).fetchone()
                        if (
                            te_row is None
                            or int(te_row["request_line_id"]) != line_id
                            or te_row["kind"] != "RELEASE"
                            or int(te_row["amount"]) != held
                        ):
                            raise ReviewError(
                                409,
                                "TOKEN_RELEASE_MISMATCH",
                                f"Expected exact RELEASE of {held} tokens on request line {line_id}",
                            )
                        post_held_row = conn.execute(
                            "SELECT held FROM v_token_held WHERE request_line_id = ?",
                            (line_id,),
                        ).fetchone()
                        if post_held_row and int(post_held_row["held"]) != 0:
                            raise ReviewError(
                                500,
                                "TOKEN_RELEASE_INCOMPLETE",
                                f"Request line {line_id} still holds {post_held_row['held']} tokens after rejection",
                            )
                        released[line_id] = held

                _write_audit(
                    conn,
                    actor_id=admin_id,
                    entity_type="request_form",
                    entity_id=form_id,
                    event="REQUEST_REVIEW_REJECTED",
                    detail={"revision": payload.revision, "reason": reason, "released_tokens": released},
                )
                return _load_request_out(conn, form_id)

            # Decision == APPROVED
            assessment = conn.execute(
                "SELECT * FROM ai_assessments "
                "WHERE request_id = ? AND revision = ? ORDER BY id DESC LIMIT 1",
                (form_id, payload.revision),
            ).fetchone()
            if assessment is None:
                raise ReviewError(
                    409,
                    "AI_ASSESSMENT_REQUIRED",
                    "No AI assessment recorded for the current request revision",
                )
            if assessment["status"] == "UNAVAILABLE" and not reason:
                raise ReviewError(
                    422,
                    "MANUAL_REASON_REQUIRED",
                    "Explicit reason is required when approving under UNAVAILABLE AI assessment",
                )

            self._validate_recipient_quota_and_holds(conn, form, line_rows)

            if g5_phase2_policy is not None:
                from app.v3.phase2.g5 import attribute_violations

                for rl in line_rows:
                    try:
                        attr_errs = attribute_violations(
                            rl["item_type_id"],
                            rl["subtype"],
                            json.loads(rl["requirements_json"]),
                            supply=False,
                            policy=g5_phase2_policy,
                        )
                    except Exception as exc:
                        raise ReviewError(
                            422,
                            "ATTRIBUTE_RULE_VIOLATION",
                            f"Request line {rl['id']} failed Phase 2 attribute validation: {exc}",
                        ) from exc
                    if attr_errs:
                        raise ReviewError(
                            422,
                            "ATTRIBUTE_RULE_VIOLATION",
                            f"Request line {rl['id']} violates Phase 2 attribute rules: {', '.join(attr_errs)}",
                        )

            conn.execute(
                "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
                "VALUES(?, ?, ?, 'ADMIN', 'APPROVED', ?, ?)",
                (form_id, payload.revision, admin_id, reason, now),
            )
            try:
                self.request_service.enter_queue(conn, form_id, payload)
            except Exception as exc:
                mapped = translate_port_error(exc, "REQUEST_PORT_ERROR")
                if mapped is not None:
                    raise mapped from exc
                raise

            refreshed = conn.execute(
                "SELECT status, approved_at FROM request_forms WHERE id = ?",
                (form_id,),
            ).fetchone()
            if refreshed is None or refreshed["status"] != "APPROVED" or refreshed["approved_at"] is None:
                raise ReviewError(
                    500,
                    "ENTER_QUEUE_INCOMPLETE",
                    "RequestService.enter_queue did not transition form to APPROVED",
                )

            post_lines = conn.execute(
                "SELECT id, quantity, approved_quantity, token_cost FROM request_lines WHERE request_id = ?",
                (form_id,),
            ).fetchall()
            for pl in post_lines:
                if int(pl["approved_quantity"]) != int(pl["quantity"]):
                    raise ReviewError(
                        500,
                        "ENTER_QUEUE_QUANTITY_MISMATCH",
                        f"Line {pl['id']} approved_quantity {pl['approved_quantity']} != {pl['quantity']}",
                    )
                expected_hold = int(pl["approved_quantity"]) * int(pl["token_cost"])
                held_after_row = conn.execute(
                    "SELECT held FROM v_token_held WHERE request_line_id = ?",
                    (pl["id"],),
                ).fetchone()
                held_after = int(held_after_row["held"]) if held_after_row else 0
                if held_after != expected_hold:
                    code = "INSUFFICIENT_TOKEN_HOLD" if held_after < expected_hold else "EXCESS_TOKEN_HOLD"
                    raise ReviewError(
                        409,
                        code,
                        f"Postcondition exact hold failed on line {pl['id']}: held={held_after}, expected={expected_hold}",
                    )

            _write_audit(
                conn,
                actor_id=admin_id,
                entity_type="request_form",
                entity_id=form_id,
                event="REQUEST_REVIEW_APPROVED",
                detail={"revision": payload.revision, "reason": reason},
            )
            return _load_request_out(conn, form_id)