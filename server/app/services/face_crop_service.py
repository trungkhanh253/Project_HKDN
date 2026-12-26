import io
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps


class FaceCropError(ValueError):
    pass


class FaceCropService:

    MODEL_PATH = (
        Path(__file__).resolve().parents[2]
        / "models"
        / "face_detection_yunet_2023mar.onnx"
    )

    SCORE_THRESHOLD = 0.85
    NMS_THRESHOLD = 0.3
    TOP_K = 5000

    MIN_FACE_SIZE = 112
    TARGET_FACE_RATIO = 0.30
    MAX_PIXELS = 20_000_000

    @classmethod
    def crop_face(cls, image_bytes: bytes) -> bytes:

        if not image_bytes:
            raise FaceCropError("Ảnh không được để trống.")

        if not cls.MODEL_PATH.is_file():
            raise RuntimeError("Không tìm thấy model YuNet.")

        # Đọc ảnh và xử lý hướng xoay EXIF.
        try:
            with Image.open(io.BytesIO(image_bytes)) as image:

                if image.width * image.height > cls.MAX_PIXELS:
                    raise FaceCropError(
                        "Ảnh vượt quá số pixel cho phép."
                    )

                if getattr(image, "n_frames", 1) != 1:
                    raise FaceCropError(
                        "Không hỗ trợ ảnh nhiều khung hình."
                    )

                image = ImageOps.exif_transpose(image)
                image = image.convert("RGB")

        except (OSError, Image.DecompressionBombError) as exc:
            raise FaceCropError(
                "Không thể đọc ảnh khuôn mặt."
            ) from exc

        width, height = image.size

        # Chuyển RGB sang BGR cho OpenCV.
        frame = cv2.cvtColor(
            np.asarray(image),
            cv2.COLOR_RGB2BGR,
        )

        # Khởi tạo detector.
        detector = cv2.FaceDetectorYN.create(
            str(cls.MODEL_PATH),
            "",
            (width, height),
            cls.SCORE_THRESHOLD,
            cls.NMS_THRESHOLD,
            cls.TOP_K,
        )

        _, faces = detector.detect(frame)

        if faces is None or len(faces) == 0:
            raise FaceCropError(
                "Không phát hiện khuôn mặt."
            )

        if len(faces) != 1:
            raise FaceCropError(
                "Ảnh phải có đúng một khuôn mặt."
            )

        x, y, w, h = map(float, faces[0][:4])

        if not all(math.isfinite(v) for v in (x, y, w, h)):
            raise FaceCropError(
                "Tọa độ khuôn mặt không hợp lệ."
            )

        if min(w, h) < cls.MIN_FACE_SIZE:
            raise FaceCropError(
                "Khuôn mặt quá nhỏ. Vui lòng chụp gần hơn."
            )

        if x < 0 or y < 0 or x + w > width or y + h > height:
            raise FaceCropError(
                "Khuôn mặt nằm ngoài khung hình."
            )

        # Xác định tâm khuôn mặt.
        center_x = x + w / 2
        center_y = y + h / 2

        # Tỷ lệ diện tích khuôn mặt trên ảnh gốc.
        face_ratio = (w * h) / (width * height)

        # Khoảng cách tương đối tới mép ảnh.
        edge_ratio = min(
            x / width,
            y / height,
            (width - x - w) / width,
            (height - y - h) / height,
        )

        # Mặt đã đủ lớn, giữ nguyên ảnh.
        if face_ratio >= 0.15:
            return image_bytes

        # Mặt sát mép, không crop thêm.
        if edge_ratio < 0.05:
            return image_bytes

        # Tính kích thước vùng crop.
        # Mục tiêu khuôn mặt chiếm khoảng 30% ảnh.
        crop_size = math.ceil(
            math.sqrt((w * h) / cls.TARGET_FACE_RATIO)
        )

        crop_size = max(
            crop_size,
            math.ceil(max(w, h) * 1.2),
        )

        crop_width = min(crop_size, width)
        crop_height = min(crop_size, height)

        left = max(
            0,
            min(round(center_x - crop_width / 2),
                width - crop_width),
        )

        top = max(
            0,
            min(round(center_y - crop_height / 2),
                height - crop_height),
        )

        right = left + crop_width
        bottom = top + crop_height

        # Crop ảnh, không phóng to ảnh gốc.
        cropped = image.crop(
            (left, top, right, bottom)
        )

        output = io.BytesIO()

        cropped.save(
            output,
            format="JPEG",
            quality=95,
            subsampling=0,
        )

        return output.getvalue()