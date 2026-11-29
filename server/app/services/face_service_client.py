import os
import json
import math
import hashlib
import uuid
import urllib.request
import urllib.error
import mimetypes


class FaceServiceError(Exception):
    """Base exception cho Face Service."""
    pass


class FaceServiceUnavailableError(FaceServiceError):
    """Lỗi khi không thể kết nối tới Face Service (sập mạng, connection refused)."""
    pass


class FaceServiceTimeoutError(FaceServiceError):
    """Lỗi khi Face Service xử lý quá thời gian quy định."""
    pass


class InvalidImageFormatError(FaceServiceError):
    """Ảnh gửi lên không đúng định dạng hoặc bị hỏng."""
    pass


class NoFaceDetectedError(FaceServiceError):
    """Không phát hiện khuôn mặt trong ảnh."""
    pass


class MultipleFacesDetectedError(FaceServiceError):
    """Phát hiện nhiều hơn 1 khuôn mặt trong ảnh."""
    pass


class FaceServiceClient:
    """
    Client kết nối tới Face Service (Nhóm 3) để trích xuất vector khuôn mặt 512 chiều.
    Hỗ trợ chế độ MOCK để các thành viên khác (TV3, TV4, TV5) phát triển song song.
    """

    DEFAULT_TIMEOUT = 5.0
    VECTOR_DIMENSION = 512
    DEFAULT_THRESHOLD = 0.60

    def __init__(self, base_url: str = None, timeout: float = None, mock: bool = None):
        self.base_url = (base_url or os.getenv("FACE_SERVICE_URL", "")).rstrip("/")
        self.api_key = os.getenv("FACE_SERVICE_API_KEY", "")
        timeout_env = os.getenv("FACE_SERVICE_TIMEOUT")
        self.timeout = float(timeout_env) if timeout_env else (timeout or self.DEFAULT_TIMEOUT)

        mock_env = os.getenv("FACE_SERVICE_MOCK", "").lower()
        if mock is not None:
            self.mock = mock
        elif mock_env in ("1", "true", "yes"):
            self.mock = True
        elif not self.base_url:
            # Nếu chưa cấu hình URL thật, tự động fallback sang MOCK để không block luồng
            self.mock = True
        else:
            self.mock = False

    def extract_embedding(self, image_bytes: bytes, filename: str = "face.jpg") -> list[float]:
        """
        Gửi ảnh sang Face Service để nhận vector 512 chiều.
        :param image_bytes: Dữ liệu nhị phân của file ảnh
        :param filename: Tên file (mặc định face.jpg)
        :return: Danh sách 512 số float (đã chuẩn hóa L2 norm)
        """
        if not image_bytes or len(image_bytes) < 100:
            raise InvalidImageFormatError("Dữ liệu ảnh rỗng hoặc không hợp lệ (dung lượng quá nhỏ).")

        if self.mock:
            return self._mock_embedding(image_bytes)

        return self._call_remote_service(image_bytes, filename)


    def extract_embeddings(
    self,
    image_bytes: bytes,
    filename: str = "face.jpg"
    ) -> dict:

        if not image_bytes or len(image_bytes) < 100:
            raise InvalidImageFormatError(
                "Dữ liệu ảnh không hợp lệ."
            )

        if self.mock:
            raise FaceServiceUnavailableError(
                "Cần Face Service thật để sinh hai vector."
            )

        return self._call_remote_service(
            image_bytes,
            filename,
            include_192=True
        )

    def _call_remote_service(
    self,
    image_bytes: bytes,
    filename: str,
    include_192: bool = False
    ):
        url = f"{self.base_url}/v1/embeddings"

        if include_192:
            url += "?include_192=true"

        content_type = mimetypes.guess_type(filename)[0] or "image/jpeg"
        boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"

        # Đóng gói multipart/form-data
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8") + image_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(body)),
                "X-API-Key": self.api_key,
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                status_code = response.status
                raw_data = response.read().decode("utf-8")
                data = json.loads(raw_data)
        except urllib.error.HTTPError as e:
            error_body = e.read().decode("utf-8", errors="ignore")
            error_code = ""
            error_msg = error_body
            try:
                err_json = json.loads(error_body)
                error_code = err_json.get("error", {}).get("code", "")
                error_msg = err_json.get("error", {}).get("message", error_body)
            except Exception:
                pass

            if e.code == 422 or error_code == "NO_FACE":
                raise NoFaceDetectedError(f"Face Service: {error_msg}")
            elif error_code == "MULTIPLE_FACES":
                raise MultipleFacesDetectedError(f"Face Service: {error_msg}")
            elif e.code in (400, 415) or error_code == "INVALID_IMAGE":
                raise InvalidImageFormatError(f"Face Service: {error_msg}")
            else:
                raise FaceServiceError(f"Face Service trả về mã lỗi HTTP {e.code}: {error_msg}")
        except urllib.error.URLError as e:
            if "timed out" in str(e.reason).lower():
                raise FaceServiceTimeoutError(f"Face Service quá thời gian phản hồi ({self.timeout}s): {e.reason}")
            raise FaceServiceUnavailableError(f"Không thể kết nối tới Face Service tại {self.base_url}: {e.reason}")
        except TimeoutError:
            raise FaceServiceTimeoutError(f"Face Service quá thời gian phản hồi ({self.timeout}s)")
        except Exception as e:
            raise FaceServiceError(f"Lỗi không xác định khi gọi Face Service: {str(e)}")

        if "embedding" not in data or not isinstance(data["embedding"], list):
            raise FaceServiceError("Face Service không trả về trường 'embedding' dạng list.")

        embedding = [float(x) for x in data["embedding"]]
        if len(embedding) != self.VECTOR_DIMENSION:
            raise FaceServiceError(
                f"Kích thước vector không hợp lệ: nhận được {len(embedding)}, kỳ vọng {self.VECTOR_DIMENSION} chiều."
            )

        if include_192:
            embedding_192 = data.get("embedding_192")

            if not isinstance(embedding_192, list):
                raise FaceServiceError(
                    "Face Service không trả về vector 192."
                )

            if len(embedding_192) != 192:
                raise FaceServiceError(
                    "Kích thước vector 192 không hợp lệ."
                )

            return {
                "embedding": embedding,
                "embedding_192": [
                    float(x) for x in embedding_192
                ],
            }

        return embedding

    def _mock_embedding(self, image_bytes: bytes) -> list[float]:
        """
        Tạo vector giả lập 512 chiều chuẩn hóa L2, có tính nhất quán (deterministic) theo nội dung ảnh.
        Cùng một ảnh đầu vào sẽ luôn sinh ra cùng một vector 512 chiều.
        """
        # Dùng băm SHA256 của ảnh làm seed
        digest = hashlib.sha256(image_bytes).digest()

        # Mở rộng digest thành 512 số float
        raw_values = []
        for i in range(self.VECTOR_DIMENSION):
            byte_idx = (i * 3) % len(digest)
            val = (digest[byte_idx] - 128) / 128.0 + (i % 7 - 3) * 0.05
            raw_values.append(val)

        # Chuẩn hóa L2 norm (để phục vụ Cosine Similarity)
        norm = math.sqrt(sum(x * x for x in raw_values))
        if norm == 0:
            norm = 1.0
        normalized = [round(x / norm, 6) for x in raw_values]
        return normalized

    @staticmethod
    def compute_similarity(vector_a: list[float], vector_b: list[float]) -> float:
        """
        Tính độ tương đồng Cosine giữa 2 vector 512 chiều.
        :return: Giá trị trong khoảng [-1.0, 1.0], càng gần 1.0 thì càng giống nhau.
        """
        if not vector_a or not vector_b or len(vector_a) != len(vector_b):
            raise ValueError("Hai vector phải có cùng số chiều và không được rỗng.")

        dot_product = sum(a * b for a, b in zip(vector_a, vector_b))
        norm_a = math.sqrt(sum(a * a for a in vector_a))
        norm_b = math.sqrt(sum(b * b for b in vector_b))

        if norm_a == 0 or norm_b == 0:
            return 0.0

        similarity = dot_product / (norm_a * norm_b)
        return round(float(similarity), 4)

    @classmethod
    def is_match(cls, vector_a: list[float], vector_b: list[float], threshold: float = None) -> bool:
        """
        Xác thực xem 2 vector có phải của cùng 1 người hay không dựa trên ngưỡng threshold.
        """
        if threshold is None:
            threshold = cls.DEFAULT_THRESHOLD
        return cls.compute_similarity(vector_a, vector_b) >= threshold


# Singleton instance để tái sử dụng
_default_client = None


def get_face_service_client() -> FaceServiceClient:
    global _default_client
    if _default_client is None:
        _default_client = FaceServiceClient()
    return _default_client
