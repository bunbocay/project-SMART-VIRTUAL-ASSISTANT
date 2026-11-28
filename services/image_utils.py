"""Image validation and optimization helper using Pillow."""

from __future__ import annotations

import base64
import io
from PIL import Image, ImageOps


def optimize_image_bytes(raw_bytes: bytes, max_dim: int = 1024, quality: int = 82) -> tuple[str, int, int]:
    """Validate and resize an uploaded image, returning (data_url, width, height)."""
    with Image.open(io.BytesIO(raw_bytes)) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
        elif img.mode == "RGBA":
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[3])
            img = bg
        img.thumbnail((max_dim, max_dim))
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=quality, optimize=True)
        b64 = base64.b64encode(out.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}", img.width, img.height
