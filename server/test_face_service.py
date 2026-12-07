"""
Script kiểm thử độc lập cho Task 4, 5, 6 (TV2 - FaceServiceClient MBF/R50).
Chạy trực tiếp bằng lệnh: python test_face_service.py
"""
import io
import json
import math
import os
import socket
import sys
import urllib.error
import urllib.parse
from unittest.mock import patch

# Thêm server/app vào sys.path để import trực tiếp services mà không phụ thuộc app/__init__.py
app_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app")
if app_dir not in sys.path:
    sys.path.insert(0, app_dir)

from services.face_service_client import (
    DEFAULT_FACE_MODEL,
    SUPPORTED_MODELS,
    FaceServiceAuthError,
    FaceServiceClient,
    FaceServiceError,
    FaceServiceModelMismatchError,
    FaceServiceTimeoutError,
    FaceServiceUnavailableError,
    InvalidImageFormatError,
    InvalidModelError,
    MultipleFacesDetectedError,
    NoFaceDetectedError,
    get_face_service_client,
    reset_face_service_client,
)


def _unit_vec(dim: int, offset: float = 0.0) -> list:
    raw = [math.sin((i + 1) * 0.1 + offset) for i in range(dim)]
    norm = math.sqrt(sum(x * x for x in raw))
    return [round(x / norm, 6) for x in raw]


class _FakeResp:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _err(code: int, payload) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "http://face-service:8000/v1/embeddings",
        code,
        "Error",
        {},
        io.BytesIO(json.dumps(payload).encode("utf-8")),
    )


def run_all_tests():
    print("=" * 70)
    print(" BẮT ĐẦU KIỂM THỬ TASK 4, 5, 6 (TV2 - FACE SERVICE CLIENT MBF/R50)")
    print("=" * 70)

    sample_img = b"\xff\xd8\xff\xe0" + b"fake_jpg_binary_header_bytes_1234567890" * 10

    # 1. Không tự động MOCK thật
    print("\n[TASK 5.1] Kiểm tra KHÔNG tự động dùng MOCK khi chạy thật...")
    with patch.dict(os.environ, {"FACE_SERVICE_URL": "", "FACE_SERVICE_BASE_URL": ""}, clear=False):
        real_client = FaceServiceClient()
        assert real_client.mock is False
        try:
            real_client.extract_embedding(sample_img)
            assert False, "Thiếu URL phải ném FaceServiceUnavailableError"
        except FaceServiceUnavailableError:
            print("  -> PASSED: Không fallback sang MOCK; ném FaceServiceUnavailableError đúng chuẩn.")

    # 2. Hỗ trợ model=mbf/r50 + X-API-Key + validate 512 & 192 chiều
    print("\n[TASK 5.2] Kiểm tra gọi model=mbf & r50, include_192 và header X-API-Key...")
    with patch("services.face_service_client.urllib.request.urlopen") as mock_open:
        mock_open.return_value = _FakeResp(
            {
                "model": "mbf",
                "dim": 512,
                "embedding": _unit_vec(512, 0.1),
                "dim_192": 192,
                "embedding_192": _unit_vec(192, 0.2),
                "detector": "retinaface",
            }
        )
        client = FaceServiceClient(
            base_url="http://face-service:8000",
            timeout=10.0,
            api_key="test-key-123",
        )
        res = client.extract_embeddings(sample_img, filename="test.png", model="mbf", include_192=True)
        req = mock_open.call_args[0][0]
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
        assert qs["model"] == ["mbf"]
        assert qs["include_192"] == ["true"]
        assert dict(req.header_items()).get("X-api-key") == "test-key-123"
        assert res["model"] == "mbf"
        assert len(res["embedding"]) == 512
        assert len(res["embedding_192"]) == 192
        print("  -> PASSED: Gửi đúng query ?model=mbf&include_192=true, X-API-Key, trả đủ 512/192.")

    # 3. Validate model sai & thiếu trường model trong response
    print("\n[TASK 6.1] Kiểm tra model trả sai và response thiếu trường model...")
    with patch("services.face_service_client.urllib.request.urlopen") as mock_open:
        client = FaceServiceClient(base_url="http://face-service:8000")

        # Model trả sai (gọi mbf nhưng trả r50)
        mock_open.return_value = _FakeResp({"model": "r50", "dim": 512, "embedding": _unit_vec(512)})
        try:
            client.extract_embeddings(sample_img, model="mbf", include_192=False)
            assert False, "Model trả sai phải bị chặn"
        except FaceServiceModelMismatchError:
            print("  -> PASSED: Chặn đúng khi yêu cầu 'mbf' nhưng service trả về 'r50'.")

        # Thiếu trường model
        mock_open.return_value = _FakeResp({"dim": 512, "embedding": _unit_vec(512)})
        try:
            client.extract_embeddings(sample_img, model="mbf", include_192=False)
            assert False, "Thiếu model phải bị chặn"
        except FaceServiceModelMismatchError:
            print("  -> PASSED: Chặn đúng khi response thiếu trường 'model'.")

        # Model đầu vào không hợp lệ
        try:
            client.extract_embeddings(sample_img, model="unknown_model", include_192=False)
            assert False, "Model đầu vào sai phải ném InvalidModelError"
        except InvalidModelError:
            print("  -> PASSED: Chặn đúng model đầu vào không thuộc ('mbf', 'r50').")

    # 4. Xử lý lỗi 422 (NO_FACE vs MULTIPLE_FACES vs model), 401 API key, Timeout
    print("\n[TASK 6.2] Kiểm tra xử lý lỗi 422, API key (401/403) và Timeout...")
    with patch("services.face_service_client.urllib.request.urlopen") as mock_open:
        client = FaceServiceClient(base_url="http://face-service:8000", timeout=2.0)

        mock_open.side_effect = _err(422, {"detail": "Ảnh có nhiều hơn một khuôn mặt (phát hiện 2 khuôn mặt)."})
        try:
            client.extract_embedding(sample_img, model="mbf")
            assert False
        except MultipleFacesDetectedError:
            print("  -> PASSED: HTTP 422 nhiều mặt -> MultipleFacesDetectedError (không nhầm với NoFace).")

        mock_open.side_effect = _err(422, {"detail": "Không phát hiện được khuôn mặt hợp lệ trong ảnh"})
        try:
            client.extract_embedding(sample_img, model="mbf")
            assert False
        except NoFaceDetectedError:
            print("  -> PASSED: HTTP 422 không có mặt -> NoFaceDetectedError.")

        mock_open.side_effect = _err(401, {"detail": "API key không hợp lệ"})
        try:
            client.extract_embedding(sample_img, model="mbf")
            assert False
        except FaceServiceAuthError:
            print("  -> PASSED: HTTP 401 sai API key -> FaceServiceAuthError.")

        mock_open.side_effect = socket.timeout("timed out")
        try:
            client.extract_embedding(sample_img, model="mbf")
            assert False
        except FaceServiceTimeoutError:
            print("  -> PASSED: Timeout -> FaceServiceTimeoutError.")

    # 5. Ảnh lỗi đầu vào & Threshold tạm thời 0.40
    print("\n[TASK 6.3] Kiểm tra ảnh rỗng/hỏng và ngưỡng tạm thời 0.40...")
    unit_mock = FaceServiceClient(mock=True)
    try:
        unit_mock.extract_embedding(b"short")
        assert False
    except InvalidImageFormatError:
        pass
    assert FaceServiceClient.get_threshold("mbf") == 0.40
    assert FaceServiceClient.get_threshold("r50") == 0.40
    assert SUPPORTED_MODELS == ("mbf", "r50")
    assert DEFAULT_FACE_MODEL == "mbf"
    reset_face_service_client()
    assert get_face_service_client() is get_face_service_client()
    print("  -> PASSED: Ảnh lỗi bị chặn, threshold mặc định = 0.40, singleton ổn định.")

    print("\n" + "=" * 70)
    print(" KẾT QUẢ: TẤT CẢ CÁC BÀI TEST TASK 4, 5, 6 (THÙY - TV2) ĐẠT 100%! ")
    print("=" * 70)


if __name__ == "__main__":
    run_all_tests()