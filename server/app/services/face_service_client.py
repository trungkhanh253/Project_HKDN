<<<<<<< HEAD
import os
import json
import math
import hashlib
import uuid
import mimetypes
import urllib.request
import urllib.error
=======
import hashlib
import json
import math
import mimetypes
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional


SUPPORTED_MODELS = ("mbf", "r50")
DEFAULT_FACE_MODEL = "mbf"

MODEL_ALIASES = {
    "mbf": "mbf",
    "w600k_mbf": "mbf",
    "w600k_mbf.onnx": "mbf",
    "arcface_mbf": "mbf",
    "r50": "r50",
    "w600k_r50": "r50",
    "w600k_r50.onnx": "r50",
    "arcface_r50": "r50",
    "insightface_512": "r50",
}
>>>>>>> origin/dtk


class FaceServiceError(Exception):
    """Base exception cho Face Service."""
<<<<<<< HEAD
    pass


class FaceServiceUnavailableError(FaceServiceError):
    """Lỗi khi không thể kết nối tới Face Service (sập mạng, connection refused)."""
    pass
=======


class FaceServiceUnavailableError(FaceServiceError):
    """Lỗi khi không thể kết nối tới Face Service (thiếu URL, sập mạng, HTTP 5xx)."""
>>>>>>> origin/dtk


class FaceServiceTimeoutError(FaceServiceError):
    """Lỗi khi Face Service xử lý quá thời gian quy định."""
<<<<<<< HEAD
    pass


class InvalidImageFormatError(FaceServiceError):
    """Ảnh gửi lên không đúng định dạng hoặc bị hỏng."""
    pass


class NoFaceDetectedError(FaceServiceError):
    """Không phát hiện khuôn mặt trong ảnh."""
    pass
=======


class FaceServiceAuthError(FaceServiceError):
    """Lỗi xác thực API key (HTTP 401/403) khi gọi Face Service."""


class InvalidImageFormatError(FaceServiceError):
    """Ảnh gửi lên không đúng định dạng, rỗng, quá lớn hoặc bị hỏng."""


class InvalidModelError(FaceServiceError):
    """Model yêu cầu không hợp lệ hoặc không được Face Service hỗ trợ."""


class FaceServiceModelMismatchError(FaceServiceError):
    """Response từ Face Service thiếu trường model hoặc trả về sai model đã yêu cầu."""


class NoFaceDetectedError(FaceServiceError):
    """Không phát hiện khuôn mặt hợp lệ trong ảnh."""
>>>>>>> origin/dtk


class MultipleFacesDetectedError(FaceServiceError):
    """Phát hiện nhiều hơn 1 khuôn mặt trong ảnh."""
<<<<<<< HEAD
    pass
=======
>>>>>>> origin/dtk


class FaceServiceClient:
    """
<<<<<<< HEAD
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

        return self._call_remote_service(image_bytes, filename, include_192=False)

    def extract_embeddings(self, image_bytes: bytes, filename: str = "face.jpg") -> dict:
        """
        Trích xuất cả hai vector 512 và 192 (khi gọi sang Face Service có hỗ trợ include_192).
        """
        if not image_bytes or len(image_bytes) < 100:
            raise InvalidImageFormatError("Dữ liệu ảnh không hợp lệ.")

        if self.mock:
            raise FaceServiceUnavailableError("Cần Face Service thật để sinh hai vector.")

        return self._call_remote_service(image_bytes, filename, include_192=True)
=======
    Client kết nối tới Face Service (Nhóm 3) để trích xuất vector khuôn mặt:
    - Vector 512 chiều theo model chỉ định (`mbf` hoặc `r50`).
    - Vector 192 chiều (MobileFaceNet) khi `include_192=True`.

    Lưu ý: KHÔNG tự động dùng MOCK khi chạy thật. Chế độ `mock=True` chỉ dành riêng cho unit test.
    """

    DEFAULT_TIMEOUT = 15.0
    VECTOR_DIMENSION = 512
    VECTOR_192_DIMENSION = 192
    DEFAULT_THRESHOLD = 0.40
    DEFAULT_MODEL = DEFAULT_FACE_MODEL

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        api_key: Optional[str] = None,
        default_model: Optional[str] = None,
        mock: bool = False,
    ):
        raw_url = (
            base_url
            if base_url is not None
            else (os.getenv("FACE_SERVICE_URL") or os.getenv("FACE_SERVICE_BASE_URL") or "")
        )
        self.base_url = raw_url.strip().rstrip("/")

        raw_path = (os.getenv("FACE_SERVICE_EMBEDDINGS_PATH") or "/v1/embeddings").strip()
        if not raw_path.startswith("/"):
            raw_path = f"/{raw_path}"
        self.embeddings_path = raw_path

        raw_health_path = (os.getenv("FACE_SERVICE_HEALTH_PATH") or "/health").strip()
        if not raw_health_path.startswith("/"):
            raw_health_path = f"/{raw_health_path}"
        self.health_path = raw_health_path

        raw_api_key = api_key if api_key is not None else os.getenv("FACE_SERVICE_API_KEY", "")
        self.api_key = raw_api_key.strip()

        if timeout is not None:
            parsed_timeout = float(timeout)
        else:
            timeout_env = (
                os.getenv("FACE_SERVICE_TIMEOUT_SECONDS")
                or os.getenv("FACE_SERVICE_TIMEOUT")
                or ""
            ).strip()
            parsed_timeout = float(timeout_env) if timeout_env else self.DEFAULT_TIMEOUT

        if parsed_timeout <= 0:
            raise ValueError("Timeout cho FaceServiceClient phải lớn hơn 0.")
        self.timeout = parsed_timeout

        raw_model = (
            default_model
            if default_model is not None
            else (os.getenv("FACE_SERVICE_DEFAULT_MODEL") or self.DEFAULT_MODEL)
        )
        self.default_model = self.normalize_model(raw_model)

        # Chỉ cho phép mock khi unit test truyền tường minh mock=True
        self.mock = bool(mock)

    @classmethod
    def normalize_model(cls, model: Optional[str]) -> str:
        """Chuẩn hóa và validate tên model về 'mbf' hoặc 'r50'."""
        if not isinstance(model, str) or not model.strip():
            raise InvalidModelError(
                f"Tên model không hợp lệ. Chỉ hỗ trợ: {', '.join(SUPPORTED_MODELS)}."
            )
        key = model.strip().lower()
        normalized = MODEL_ALIASES.get(key)
        if normalized not in SUPPORTED_MODELS:
            raise InvalidModelError(
                f"Model '{model}' không được hỗ trợ. Chỉ hỗ trợ: {', '.join(SUPPORTED_MODELS)}."
            )
        return normalized

    @classmethod
    def get_threshold(cls, model: Optional[str] = None) -> float:
        """Lấy ngưỡng cosine similarity theo model (mặc định tạm thời 0.40 cho cả mbf và r50)."""
        if model is not None:
            norm_model = cls.normalize_model(model)
            env_key = f"FACE_SERVICE_THRESHOLD_{norm_model.upper()}"
            env_val = (os.getenv(env_key) or "").strip()
            if env_val:
                return float(env_val)

        fallback_env = (os.getenv("FACE_SERVICE_MATCH_THRESHOLD") or "").strip()
        if fallback_env:
            return float(fallback_env)
        return cls.DEFAULT_THRESHOLD

    @classmethod
    def validate_vector(
        cls,
        vector: Any,
        expected_dim: int,
        label: str = "embedding",
    ) -> List[float]:
        """Validate kích thước vector (512 hoặc 192), kiểu số hữu hạn và khác vector 0."""
        if not isinstance(vector, (list, tuple)):
            raise FaceServiceError(f"Face Service không trả về trường '{label}' dạng danh sách.")

        if len(vector) != expected_dim:
            raise FaceServiceError(
                f"Kích thước vector '{label}' không hợp lệ: nhận được {len(vector)}, kỳ vọng {expected_dim} chiều."
            )

        parsed: List[float] = []
        norm_sq = 0.0
        for idx, item in enumerate(vector):
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise FaceServiceError(
                    f"Phần tử thứ {idx} của vector '{label}' không phải giá trị số hợp lệ."
                )
            val = float(item)
            if not math.isfinite(val):
                raise FaceServiceError(
                    f"Phần tử thứ {idx} của vector '{label}' chứa giá trị không hữu hạn (NaN/Inf)."
                )
            parsed.append(val)
            norm_sq += val * val

        if norm_sq <= 0.0:
            raise FaceServiceError(f"Vector '{label}' không hợp lệ (toàn giá trị 0).")

        return parsed

    def health_check(self) -> Dict[str, Any]:
        """Kiểm tra trạng thái hoạt động của Face Service thật qua endpoint /health."""
        if not self.base_url:
            raise FaceServiceUnavailableError("Chưa cấu hình FACE_SERVICE_URL cho Face Service.")

        url = f"{self.base_url}{self.health_path}"
        headers = {}
        if self.api_key:
            headers["X-API-Key"] = self.api_key

        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise FaceServiceAuthError(f"Face Service từ chối xác thực API key (HTTP {e.code}).") from e
            raise FaceServiceUnavailableError(f"Face Service /health trả về HTTP {e.code}.") from e
        except (TimeoutError, socket.timeout) as e:
            raise FaceServiceTimeoutError(
                f"Face Service /health quá thời gian phản hồi ({self.timeout}s)."
            ) from e
        except urllib.error.URLError as e:
            if isinstance(e.reason, (TimeoutError, socket.timeout)) or "timed out" in str(e.reason).lower():
                raise FaceServiceTimeoutError(
                    f"Face Service /health quá thời gian phản hồi ({self.timeout}s): {e.reason}"
                ) from e
            raise FaceServiceUnavailableError(
                f"Không thể kết nối tới Face Service tại {self.base_url}: {e.reason}"
            ) from e

    def extract_embedding(
        self,
        image_bytes: bytes,
        filename: str = "face.jpg",
        *,
        model: Optional[str] = None,
        detector: Optional[str] = None,
    ) -> List[float]:
        """
        Gửi ảnh sang Face Service để nhận vector 512 chiều (tương thích ngược cho caller chỉ cần list 512 float).
        """
        result = self.extract_embeddings(
            image_bytes,
            filename=filename,
            model=model,
            include_192=False,
            detector=detector,
        )
        return result["embedding"]

    def extract_embeddings(
        self,
        image_bytes: bytes,
        filename: str = "face.jpg",
        *,
        model: Optional[str] = None,
        include_192: bool = True,
        detector: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Trích xuất vector 512 chiều (kèm model identity 'mbf'/'r50') và tùy chọn vector 192 chiều.

        Trả về dict chuẩn:
        {
            "model": "mbf" | "r50",
            "dim": 512,
            "embedding": [...512 floats...],
            "dim_192": 192 | None,
            "embedding_192": [...192 floats...] | None,
            "detector": str | None,
        }
        """
        if not isinstance(image_bytes, (bytes, bytearray)) or len(image_bytes) < 100:
            raise InvalidImageFormatError(
                "Dữ liệu ảnh rỗng hoặc không hợp lệ (dung lượng quá nhỏ)."
            )

        requested_model = self.normalize_model(model if model is not None else self.default_model)

        if self.mock:
            return self._mock_embeddings(
                bytes(image_bytes),
                model=requested_model,
                include_192=include_192,
                detector=detector,
            )

        return self._call_remote_service(
            bytes(image_bytes),
            filename=filename,
            model=requested_model,
            include_192=include_192,
            detector=detector,
        )

    @staticmethod
    def _parse_error_payload(error_body: str) -> Dict[str, Any]:
        """
        Phân tích body lỗi từ cả 2 định dạng:
        - FastAPI chuẩn: {"detail": "..."} hoặc {"detail": [{"loc": [...], "msg": "..."}]}
        - Chuẩn lỗi JSON: {"error": {"code": "...", "message": "..."}} hoặc {"code": "...", "message": "..."}
        """
        error_code = ""
        error_msg = (error_body or "").strip()
        invalid_fields: List[str] = []

        try:
            payload = json.loads(error_body)
        except Exception:
            return {"code": error_code, "message": error_msg, "fields": invalid_fields}

        if not isinstance(payload, dict):
            return {"code": error_code, "message": str(payload), "fields": invalid_fields}

        if isinstance(payload.get("error"), dict):
            error_code = str(payload["error"].get("code") or "").strip().upper()
            error_msg = str(payload["error"].get("message") or error_msg).strip()
        elif "code" in payload and "message" in payload:
            error_code = str(payload.get("code") or "").strip().upper()
            error_msg = str(payload.get("message") or error_msg).strip()
        elif "detail" in payload:
            detail = payload["detail"]
            if isinstance(detail, str):
                error_msg = detail.strip()
            elif isinstance(detail, dict):
                error_code = str(detail.get("code") or "").strip().upper()
                error_msg = str(detail.get("message") or detail).strip()
            elif isinstance(detail, list):
                msgs = []
                for item in detail:
                    if isinstance(item, dict):
                        loc = item.get("loc") or []
                        for part in loc:
                            if isinstance(part, str):
                                invalid_fields.append(part.lower())
                        msg = item.get("msg")
                        if msg:
                            msgs.append(str(msg))
                    else:
                        msgs.append(str(item))
                if msgs:
                    error_msg = "; ".join(msgs)

        return {"code": error_code, "message": error_msg, "fields": invalid_fields}

    @classmethod
    def _raise_for_http_error(cls, status_code: int, error_body: str) -> None:
        parsed = cls._parse_error_payload(error_body)
        error_code = parsed["code"]
        error_msg = parsed["message"] or f"HTTP {status_code}"
        lower_msg = error_msg.lower()
        fields = set(parsed["fields"])

        if status_code in (401, 403) or error_code in ("UNAUTHORIZED", "INVALID_API_KEY", "FORBIDDEN"):
            raise FaceServiceAuthError(
                f"Face Service từ chối xác thực API key (HTTP {status_code}): {error_msg}"
            )

        if status_code >= 500 or error_code == "SERVICE_BUSY":
            raise FaceServiceUnavailableError(
                f"Face Service đang gặp sự cố (HTTP {status_code}): {error_msg}"
            )

        is_model_error = (
            error_code in ("INVALID_MODEL", "MODEL_NOT_FOUND", "UNSUPPORTED_MODEL", "MODEL_UNAVAILABLE")
            or "model" in fields
            or (
                "model" in lower_msg
                and any(
                    kw in lower_msg
                    for kw in (
                        "không hợp lệ",
                        "không hỗ trợ",
                        "chưa hỗ trợ",
                        "không tìm thấy",
                        "thiếu",
                        "invalid",
                        "unsupported",
                        "not found",
                        "missing",
                        "unavailable",
                    )
                )
            )
        )

        if is_model_error:
            raise InvalidModelError(f"Face Service lỗi model (HTTP {status_code}): {error_msg}")

        if status_code in (400, 413, 415) or error_code in ("INVALID_IMAGE", "IMAGE_TOO_LARGE"):
            raise InvalidImageFormatError(f"Face Service: {error_msg}")

        if status_code == 422:
            if (
                error_code == "MULTIPLE_FACES"
                or "nhiều hơn một khuôn mặt" in lower_msg
                or "nhiều khuôn mặt" in lower_msg
                or "multiple face" in lower_msg
                or "more than one face" in lower_msg
            ):
                raise MultipleFacesDetectedError(f"Face Service: {error_msg}")

            if (
                error_code == "NO_FACE"
                or "không phát hiện" in lower_msg
                or "không tìm thấy khuôn mặt" in lower_msg
                or "no face" in lower_msg
                or "align" in lower_msg
            ):
                raise NoFaceDetectedError(f"Face Service: {error_msg}")

            raise FaceServiceError(f"Face Service từ chối xử lý ảnh (HTTP 422): {error_msg}")

        raise FaceServiceError(f"Face Service trả về mã lỗi HTTP {status_code}: {error_msg}")
>>>>>>> origin/dtk

    def _call_remote_service(
        self,
        image_bytes: bytes,
        filename: str,
<<<<<<< HEAD
        include_192: bool = False
    ):
        url = f"{self.base_url}/v1/embeddings"
        if include_192:
            url += "?include_192=true"
=======
        *,
        model: str,
        include_192: bool = False,
        detector: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not self.base_url:
            raise FaceServiceUnavailableError(
                "Chưa cấu hình FACE_SERVICE_URL cho Face Service thật (không dùng MOCK)."
            )

        query_params: Dict[str, str] = {
            "model": model,
            "include_192": "true" if include_192 else "false",
        }
        if detector:
            query_params["detector"] = detector.strip().lower()

        url = f"{self.base_url}{self.embeddings_path}?{urllib.parse.urlencode(query_params)}"
>>>>>>> origin/dtk

        content_type = mimetypes.guess_type(filename)[0] or "image/jpeg"
        boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"

<<<<<<< HEAD
        # Đóng gói multipart/form-data
=======
>>>>>>> origin/dtk
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8") + image_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

        headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body)),
        }
        if self.api_key:
            headers["X-API-Key"] = self.api_key

        req = urllib.request.Request(
            url,
            data=body,
            headers=headers,
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
<<<<<<< HEAD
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
                raise FaceServiceError("Face Service không trả về vector 192.")
            if len(embedding_192) != 192:
                raise FaceServiceError("Kích thước vector 192 không hợp lệ.")
            return {
                "embedding": embedding,
                "embedding_192": [float(x) for x in embedding_192],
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
=======
                raw_data = response.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            error_body = e.read().decode("utf-8", errors="ignore")
            self._raise_for_http_error(e.code, error_body)
        except (TimeoutError, socket.timeout) as e:
            raise FaceServiceTimeoutError(
                f"Face Service quá thời gian phản hồi ({self.timeout}s)."
            ) from e
        except urllib.error.URLError as e:
            if isinstance(e.reason, (TimeoutError, socket.timeout)) or "timed out" in str(e.reason).lower():
                raise FaceServiceTimeoutError(
                    f"Face Service quá thời gian phản hồi ({self.timeout}s): {e.reason}"
                ) from e
            raise FaceServiceUnavailableError(
                f"Không thể kết nối tới Face Service tại {self.base_url}: {e.reason}"
            ) from e
        except FaceServiceError:
            raise
        except Exception as e:
            raise FaceServiceError(f"Lỗi không xác định khi gọi Face Service: {str(e)}") from e

        try:
            data = json.loads(raw_data)
        except json.JSONDecodeError as e:
            raise FaceServiceError("Face Service trả về dữ liệu không phải JSON hợp lệ.") from e

        if not isinstance(data, dict):
            raise FaceServiceError("Face Service phải trả về JSON object.")

        # 1. Validate trường model trả về: bắt buộc có và phải khớp model đã yêu cầu
        raw_returned_model = data.get("model")
        if raw_returned_model is None:
            raw_returned_model = data.get("embedding_model")

        if not isinstance(raw_returned_model, str) or not raw_returned_model.strip():
            raise FaceServiceModelMismatchError(
                f"Face Service thiếu trường 'model' trong response (đang yêu cầu model '{model}')."
            )

        try:
            returned_model = self.normalize_model(raw_returned_model)
        except InvalidModelError as e:
            raise FaceServiceModelMismatchError(
                f"Face Service trả về model không hợp lệ '{raw_returned_model}' (đang yêu cầu '{model}')."
            ) from e

        if returned_model != model:
            raise FaceServiceModelMismatchError(
                f"Face Service trả về sai model: yêu cầu '{model}', nhưng nhận được '{returned_model}'."
            )

        # 2. Validate vector 512 chiều
        if data.get("dim") is not None and data.get("dim") != self.VECTOR_DIMENSION:
            raise FaceServiceError(
                f"Trường 'dim' không khớp: nhận được {data.get('dim')}, kỳ vọng {self.VECTOR_DIMENSION}."
            )
        embedding_512 = self.validate_vector(
            data.get("embedding"),
            expected_dim=self.VECTOR_DIMENSION,
            label="embedding",
        )

        # 3. Validate vector 192 chiều nếu include_192=True
        embedding_192: Optional[List[float]] = None
        if include_192:
            if data.get("dim_192") is not None and data.get("dim_192") != self.VECTOR_192_DIMENSION:
                raise FaceServiceError(
                    f"Trường 'dim_192' không khớp: nhận được {data.get('dim_192')}, kỳ vọng {self.VECTOR_192_DIMENSION}."
                )
            embedding_192 = self.validate_vector(
                data.get("embedding_192"),
                expected_dim=self.VECTOR_192_DIMENSION,
                label="embedding_192",
            )

        return {
            "model": returned_model,
            "dim": self.VECTOR_DIMENSION,
            "embedding": embedding_512,
            "dim_192": self.VECTOR_192_DIMENSION if embedding_192 is not None else None,
            "embedding_192": embedding_192,
            "detector": data.get("detector"),
        }

    def _mock_vector(self, image_bytes: bytes, dim: int, salt: str) -> List[float]:
        """Sinh vector giả lập L2-norm deterministic (CHỈ dùng cho unit test)."""
        digest = hashlib.sha256(salt.encode("utf-8") + b":" + image_bytes).digest()
        raw_values = []
        for i in range(dim):
>>>>>>> origin/dtk
            byte_idx = (i * 3) % len(digest)
            val = (digest[byte_idx] - 128) / 128.0 + (i % 7 - 3) * 0.05
            raw_values.append(val)

<<<<<<< HEAD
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
=======
        norm = math.sqrt(sum(x * x for x in raw_values)) or 1.0
        return [round(x / norm, 6) for x in raw_values]

    def _mock_embedding(self, image_bytes: bytes, model: Optional[str] = None) -> List[float]:
        """Sinh vector giả lập 512 chiều L2-norm (CHỈ dùng cho unit test)."""
        norm_model = self.normalize_model(model if model is not None else self.default_model)
        return self._mock_vector(image_bytes, self.VECTOR_DIMENSION, salt=f"512:{norm_model}")

    def _mock_embeddings(
        self,
        image_bytes: bytes,
        *,
        model: str,
        include_192: bool,
        detector: Optional[str] = None,
    ) -> Dict[str, Any]:
        emb_512 = self._mock_vector(image_bytes, self.VECTOR_DIMENSION, salt=f"512:{model}")
        emb_192 = (
            self._mock_vector(image_bytes, self.VECTOR_192_DIMENSION, salt="192:mobilefacenet")
            if include_192
            else None
        )
        return {
            "model": model,
            "dim": self.VECTOR_DIMENSION,
            "embedding": emb_512,
            "dim_192": self.VECTOR_192_DIMENSION if include_192 else None,
            "embedding_192": emb_192,
            "detector": detector or "mock",
        }

    @staticmethod
    def compute_similarity(vector_a: List[float], vector_b: List[float]) -> float:
        """
        Tính độ tương đồng Cosine giữa 2 vector cùng chiều.
>>>>>>> origin/dtk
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
<<<<<<< HEAD
    def is_match(cls, vector_a: list[float], vector_b: list[float], threshold: float = None) -> bool:
        """
        Xác thực xem 2 vector có phải của cùng 1 người hay không dựa trên ngưỡng threshold.
        """
        if threshold is None:
            threshold = cls.DEFAULT_THRESHOLD
        return cls.compute_similarity(vector_a, vector_b) >= threshold


# Singleton instance để tái sử dụng
_default_client = None
=======
    def is_match(
        cls,
        vector_a: List[float],
        vector_b: List[float],
        threshold: Optional[float] = None,
        *,
        model: Optional[str] = None,
    ) -> bool:
        """
        Xác thực xem 2 vector có phải của cùng 1 người hay không dựa trên ngưỡng threshold.
        """
        effective_threshold = (
            cls.get_threshold(model=model) if threshold is None else float(threshold)
        )
        return cls.compute_similarity(vector_a, vector_b) >= effective_threshold


# Singleton instance để tái sử dụng
_default_client: Optional[FaceServiceClient] = None
>>>>>>> origin/dtk


def get_face_service_client() -> FaceServiceClient:
    global _default_client
    if _default_client is None:
        _default_client = FaceServiceClient()
    return _default_client
<<<<<<< HEAD
=======


def reset_face_service_client() -> None:
    """Reset singleton (phục vụ unit test khi đổi biến môi trường)."""
    global _default_client
    _default_client = None
>>>>>>> origin/dtk
