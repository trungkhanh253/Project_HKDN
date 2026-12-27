"""File preflight and optional native-resolution measurements."""
from io import BytesIO
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from ..catalog import FORMATS, FLAGS, LIMITS


def preflight(raw, filename, mime, cfg):
    try:
        with Image.open(BytesIO(raw)) as im:
            if im.width * im.height > cfg.max_pixels:
                return "pixels"
            if im.format in {"GIF","TIFF","PNG","WEBP"} and (
                    getattr(im, "is_animated", False) or getattr(im, "n_frames", 1) != 1):
                return "frames"
            if im.format not in FORMATS:
                return "format"
            ext = Path(filename or "").suffix.lower()
            if ((ext and ext not in FORMATS[im.format]) or
                    mime not in (None, "", "application/octet-stream", Image.MIME.get(im.format))):
                return "type"
            if "opaque" in cfg.extra_checks and ("A" in im.getbands() or "transparency" in im.info):
                if im.convert("RGBA").getchannel("A").getextrema()[0] < 255:
                    return "opaque"
    except Image.DecompressionBombError:
        return "pixels"
    except (OSError, SyntaxError, ValueError, OverflowError, EOFError, IndexError):
        return "decode"


def check_limit(name, value, cfg):
    lo, hi = cfg.bounds(name)
    ok = value is not None and np.isfinite(value) and (lo is None or value >= lo) and (hi is None or value <= hi)
    return dict(name=name, value=float(value) if value is not None and np.isfinite(value) else None,
                passed=bool(ok), code=LIMITS[name][0] if value is not None else "INCONCLUSIVE",
                rule=f">= {lo}" if lo is not None else f"<= {hi}")


def input_checks(image, cfg):
    h, w = image.shape[:2]
    for name, value in (("resolution", min(w, h)), ("aspect", max(w, h)/min(w, h))):
        if name in cfg.extra_checks:
            yield check_limit(name, value, cfg)
    if "color" in cfg.extra_checks:
        color = any(not np.array_equal(image[:, :, i], image[:, :, 1]) for i in (0, 2))
        yield dict(name="color", value=color, passed=color, code=FLAGS["color"][0], rule="RGB")


def invalid_face(face, image):
    h, w = image.shape[:2]
    box, points = np.asarray(face.bbox), np.asarray(face.kps)
    if (box.shape != (4,) or box.dtype.kind not in "fiu" or not np.isfinite(box).all()
            or not np.isscalar(face.score) or not isinstance(face.score, (float, int, np.floating, np.integer))
            or not 0 <= face.score <= 1):
        return "bbox"
    x, y, r, b = box
    if not (-w <= x < w and -h <= y < h and max(0, x) < r <= 2*w and max(0, y) < b <= 2*h):
        return "bbox"
    if (points.shape != (5, 2) or points.dtype.kind not in "fiu" or not np.isfinite(points).all()
            or (points < 0).any() or (points >= [w, h]).any()):
        return "landmarks"


def crop(image, bbox):
    h, w = image.shape[:2]
    x, y = np.floor(bbox[:2]).astype(int)
    r, b = np.ceil(bbox[2:]).astype(int)
    return image[max(0,y):min(h,b), max(0,x):min(w,r)]


def block_delta(gray, start):
    diff = np.abs(np.diff(gray.astype(np.float32), axis=1))
    boundary = (np.arange(1, gray.shape[1]) + start) % 8 == 0
    if not boundary.any() or boundary.all():
        return None
    return max(0., float(diff[:, boundary].mean() - diff[:, ~boundary].mean()))


def native_checks(image, bbox, cfg):
    names = [n for n in LIMITS if n in cfg.extra_checks and n not in ("resolution", "aspect")]
    if not names:
        return
    face = crop(image, bbox)
    gray = cv2.cvtColor(face, cv2.COLOR_BGR2GRAY)
    for name in names:
        value = None
        if name == "contrast":
            value = gray.std()
        elif name == "shadow":
            value = (gray <= 15).mean()
        elif name == "highlight":
            value = (gray >= 245).mean()
        elif name == "backlight":
            total = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            if total.size > gray.size:
                value = (float(total.sum()) - float(gray.sum())) / (total.size - gray.size) - gray.mean()
        elif name == "color_cast":
            value = np.ptp(cv2.mean(face)[:3])
        elif name == "focus":
            value = sum(np.mean(cv2.Sobel(gray, cv2.CV_32F, dx, 1-dx)**2) for dx in (0, 1))
        elif name == "blocking":
            values = [block_delta(g, max(0, int(v))) for g, v in zip((gray, gray.T), bbox)]
            if None not in values:
                value = max(values)
        elif name == "local_shadow":
            value = np.ptp(cv2.resize(gray, (3, 3), interpolation=cv2.INTER_AREA))
        elif name == "noise":
            smooth = cv2.GaussianBlur(gray, (5, 5), 1)
            quiet = cv2.morphologyEx(smooth, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) < 15
            residual = cv2.absdiff(gray, cv2.medianBlur(gray, 3))[quiet]
            if residual.size >= 64:
                value = np.median(residual) / .6745
        yield check_limit(name, value, cfg)



def portrait_crop(image, bbox):
    """Keep local context around an already detected face for semantic screening."""
    x, y, right, bottom = map(float, bbox)
    radius = max(right - x, bottom - y) * .9
    cx, cy = (x + right) / 2, (y + bottom) / 2
    return crop(image, np.array([cx-radius, cy-radius, cx+radius, cy+radius]))


def detail_ratio(aligned):
    """Second- to first-derivative energy on aligned eyes and central face."""
    gray = cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY).astype(np.float32)
    lap = cv2.Laplacian(gray, cv2.CV_32F)
    grad = cv2.Sobel(gray, cv2.CV_32F, 1, 0)**2 + cv2.Sobel(gray, cv2.CV_32F, 0, 1)**2
    regions = (np.s_[37:98,23:89], np.s_[40:62,21:91])
    # Quantisation noise alone can make a flat region appear relatively sharp.
    return max(float(lap[r].var()) / max(float(grad[r].mean()), 256.) for r in regions)
