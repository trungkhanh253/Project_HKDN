"""Shared byte decoder for API uploads and offline evaluation."""
from pathlib import Path

from io import BytesIO
from PIL import Image
import cv2
import numpy as np


class PixelLimitError(ValueError):
    pass


def decode_image(data: bytes, max_pixels: int | None = None) -> np.ndarray:
    """Decode BGR pixels, applying EXIF (including reflection) exactly once.

    OpenCV IMREAD_COLOR honors orientation; do not additionally transpose EXIF
    or use IMREAD_UNCHANGED / IMREAD_IGNORE_ORIENTATION here.
    """
    if not data:
        raise ValueError("File ảnh rỗng")
    if max_pixels is not None:
        try:
            with Image.open(BytesIO(data)) as header:
                if header.width * header.height > max_pixels:
                    raise PixelLimitError("IMAGE_TOO_LARGE")
        except Image.DecompressionBombError as exc:
            raise PixelLimitError("IMAGE_TOO_LARGE") from exc
        except (OSError, SyntaxError, OverflowError) as exc:
            raise ValueError("INVALID_IMAGE") from exc
    try:
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error as exc:
        raise ValueError("Không đọc được ảnh (định dạng không hỗ trợ)") from exc
    if img is None:
        raise ValueError("Không đọc được ảnh (định dạng không hỗ trợ)")
    if max_pixels is not None and img.shape[0] * img.shape[1] > max_pixels:
        raise PixelLimitError("IMAGE_TOO_LARGE")
    return img


def read_image(path: str | Path) -> np.ndarray:
    """Use the upload decoder for local files too (including Unicode paths)."""
    return decode_image(Path(path).read_bytes())
