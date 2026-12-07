<<<<<<< HEAD
import math
import unittest
try:
    import pytest
except ImportError:
    pytest = None

from app.services.face_service_client import (
    FaceServiceClient,
    InvalidImageFormatError,
    get_face_service_client,
)


class TestFaceServiceClient(unittest.TestCase):
    def test_mock_dimension_and_norm(self):
        """Kiểm tra mock service sinh đúng 512 số float và chuẩn hóa L2 norm xấp xỉ 1.0."""
        client = FaceServiceClient(mock=True)
        fake_image_bytes = b"fake_image_header_bytes_for_testing" * 10

        embedding = client.extract_embedding(fake_image_bytes)

        self.assertIsInstance(embedding, list)
        self.assertEqual(len(embedding), 512)
        self.assertTrue(all(isinstance(x, float) for x in embedding))

        # Tính L2 norm
        l2_norm = math.sqrt(sum(x * x for x in embedding))
        self.assertAlmostEqual(l2_norm, 1.0, places=2)

    def test_mock_determinism(self):
        """Cùng một ảnh phải sinh ra cùng một vector, khác ảnh thì khác vector."""
        client = FaceServiceClient(mock=True)
        image_1 = b"student_avatar_image_number_1_content_data" * 5
        image_2 = b"student_avatar_image_number_2_different_data" * 5

        vec1_a = client.extract_embedding(image_1)
        vec1_b = client.extract_embedding(image_1)
        vec2 = client.extract_embedding(image_2)

        # Cùng ảnh
        self.assertEqual(vec1_a, vec1_b)
        self.assertEqual(client.compute_similarity(vec1_a, vec1_b), 1.0)
        self.assertTrue(client.is_match(vec1_a, vec1_b, threshold=0.6))

        # Khác ảnh
        sim = client.compute_similarity(vec1_a, vec2)
        self.assertLess(sim, 1.0)

    def test_invalid_image(self):
        """Dữ liệu ảnh rỗng hoặc quá nhỏ phải ném ra InvalidImageFormatError."""
        client = FaceServiceClient(mock=True)

        with self.assertRaises(InvalidImageFormatError):
            client.extract_embedding(b"")

        with self.assertRaises(InvalidImageFormatError):
            client.extract_embedding(b"too_short")

    def test_cosine_similarity_logic(self):
        """Kiểm tra thuật toán cosine similarity và ngưỡng matching."""
        # Hai vector vuông góc (orthogonal)
        v1 = [1.0, 0.0] + [0.0] * 510
        v2 = [0.0, 1.0] + [0.0] * 510
        self.assertEqual(FaceServiceClient.compute_similarity(v1, v2), 0.0)
        self.assertFalse(FaceServiceClient.is_match(v1, v2, threshold=0.60))

        # Hai vector cùng hướng
        v3 = [0.5, 0.5] + [0.0] * 510
        self.assertAlmostEqual(FaceServiceClient.compute_similarity(v3, v3), 1.0, places=3)
        self.assertTrue(FaceServiceClient.is_match(v3, v3, threshold=0.60))

    def test_singleton(self):
        """Kiểm tra hàm helper trả về cùng 1 singleton client."""
        client_1 = get_face_service_client()
        client_2 = get_face_service_client()
        self.assertIs(client_1, client_2)
=======
import io
import json
import math
import os
import socket
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import patch

from app.services.face_service_client import (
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


def _unit_vector(dim: int, offset: float = 0.01) -> list:
    raw = [math.sin((i + 1) * 0.1 + offset) for i in range(dim)]
    norm = math.sqrt(sum(x * x for x in raw))
    return [round(x / norm, 6) for x in raw]


class _FakeHTTPResponse:
    def __init__(self, payload, status: int = 200):
        self.status = status
        self._body = (
            payload.encode("utf-8")
            if isinstance(payload, str)
            else json.dumps(payload).encode("utf-8")
        )

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _http_error(code: int, payload) -> urllib.error.HTTPError:
    body = (
        payload.encode("utf-8")
        if isinstance(payload, str)
        else json.dumps(payload).encode("utf-8")
    )
    return urllib.error.HTTPError(
        url="http://face-service:8000/v1/embeddings",
        code=code,
        msg="Error",
        hdrs={},
        fp=io.BytesIO(body),
    )


class TestFaceServiceClientContract(unittest.TestCase):
    SAMPLE_IMAGE = b"\xff\xd8\xff\xe0" + b"valid_jpeg_payload_bytes_for_test" * 10

    def tearDown(self):
        reset_face_service_client()

    # ------------------------------------------------------------------
    # 1. Cấu hình, Không dùng MOCK thật, Env vars
    # ------------------------------------------------------------------
    def test_no_auto_mock_when_url_missing(self):
        """Task 5: Mặc định KHÔNG dùng MOCK thật; thiếu FACE_SERVICE_URL phải báo Unavailable."""
        with patch.dict(os.environ, {"FACE_SERVICE_URL": "", "FACE_SERVICE_BASE_URL": ""}, clear=False):
            client = FaceServiceClient()
            self.assertFalse(client.mock)
            with self.assertRaises(FaceServiceUnavailableError):
                client.extract_embedding(self.SAMPLE_IMAGE)
            with self.assertRaises(FaceServiceUnavailableError):
                client.extract_embeddings(self.SAMPLE_IMAGE)

    def test_env_configuration_matches_docker_compose(self):
        env = {
            "FACE_SERVICE_URL": "",
            "FACE_SERVICE_BASE_URL": "http://face-service:8000/",
            "FACE_SERVICE_API_KEY": "secret-key-123",
            "FACE_SERVICE_TIMEOUT_SECONDS": "12.5",
            "FACE_SERVICE_DEFAULT_MODEL": "mbf",
            "FACE_SERVICE_THRESHOLD_MBF": "0.42",
            "FACE_SERVICE_THRESHOLD_R50": "0.40",
        }
        with patch.dict(os.environ, env, clear=False):
            client = FaceServiceClient()
            self.assertEqual(client.base_url, "http://face-service:8000")
            self.assertEqual(client.api_key, "secret-key-123")
            self.assertEqual(client.timeout, 12.5)
            self.assertEqual(client.default_model, "mbf")
            self.assertEqual(client.get_threshold("mbf"), 0.42)
            self.assertEqual(client.get_threshold("r50"), 0.40)

    def test_model_normalization_and_validation(self):
        self.assertEqual(SUPPORTED_MODELS, ("mbf", "r50"))
        self.assertEqual(DEFAULT_FACE_MODEL, "mbf")
        self.assertEqual(FaceServiceClient.normalize_model("mbf"), "mbf")
        self.assertEqual(FaceServiceClient.normalize_model("w600k_mbf"), "mbf")
        self.assertEqual(FaceServiceClient.normalize_model("R50"), "r50")
        self.assertEqual(FaceServiceClient.normalize_model("w600k_r50.onnx"), "r50")

        for bad_model in ("", "   ", "resnet100", "facenet", None):
            with self.assertRaises(InvalidModelError):
                FaceServiceClient.normalize_model(bad_model)

    # ------------------------------------------------------------------
    # 2. Gọi remote thành công với model=mbf/r50, include_192, X-API-Key
    # ------------------------------------------------------------------
    @patch("app.services.face_service_client.urllib.request.urlopen")
    def test_extract_embeddings_mbf_with_192_and_api_key(self, mock_urlopen):
        captured = {}

        def fake_open(req, timeout=None):
            captured["url"] = req.full_url
            captured["headers"] = dict(req.header_items())
            captured["timeout"] = timeout
            return _FakeHTTPResponse(
                {
                    "model": "mbf",
                    "dim": 512,
                    "embedding": _unit_vector(512, 0.1),
                    "dim_192": 192,
                    "embedding_192": _unit_vector(192, 0.2),
                    "detector": "retinaface",
                }
            )

        mock_urlopen.side_effect = fake_open
        client = FaceServiceClient(
            base_url="http://face-service:8000",
            timeout=9.0,
            api_key="my-api-key",
        )
        res = client.extract_embeddings(
            self.SAMPLE_IMAGE,
            filename="avatar.png",
            model="mbf",
            include_192=True,
            detector="retinaface",
        )

        parsed_url = urllib.parse.urlparse(captured["url"])
        query = urllib.parse.parse_qs(parsed_url.query)
        self.assertEqual(parsed_url.path, "/v1/embeddings")
        self.assertEqual(query["model"], ["mbf"])
        self.assertEqual(query["include_192"], ["true"])
        self.assertEqual(query["detector"], ["retinaface"])
        self.assertEqual(captured["headers"].get("X-api-key"), "my-api-key")
        self.assertEqual(captured["timeout"], 9.0)

        self.assertEqual(res["model"], "mbf")
        self.assertEqual(res["dim"], 512)
        self.assertEqual(len(res["embedding"]), 512)
        self.assertEqual(res["dim_192"], 192)
        self.assertEqual(len(res["embedding_192"]), 192)
        self.assertEqual(res["detector"], "retinaface")

    @patch("app.services.face_service_client.urllib.request.urlopen")
    def test_extract_embedding_r50_without_192_accepts_alias(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHTTPResponse(
            {
                "model": "w600k_r50",
                "dim": 512,
                "embedding": _unit_vector(512, 0.3),
            }
        )
        client = FaceServiceClient(base_url="http://face-service:8000")
        vec = client.extract_embedding(self.SAMPLE_IMAGE, model="r50")
        self.assertEqual(len(vec), 512)
        req_url = mock_urlopen.call_args[0][0].full_url
        query = urllib.parse.parse_qs(urllib.parse.urlparse(req_url).query)
        self.assertEqual(query["model"], ["r50"])
        self.assertEqual(query["include_192"], ["false"])

    # ------------------------------------------------------------------
    # 3. Task 6: Model trả sai, thiếu trường model, vector sai chiều / NaN
    # ------------------------------------------------------------------
    @patch("app.services.face_service_client.urllib.request.urlopen")
    def test_model_mismatch_raises_error(self, mock_urlopen):
        """Yêu cầu MBF nhưng service trả về R50 -> phải chặn, không gắn nhầm nhãn."""
        mock_urlopen.return_value = _FakeHTTPResponse(
            {
                "model": "r50",
                "dim": 512,
                "embedding": _unit_vector(512),
            }
        )
        client = FaceServiceClient(base_url="http://face-service:8000")
        with self.assertRaises(FaceServiceModelMismatchError):
            client.extract_embeddings(self.SAMPLE_IMAGE, model="mbf", include_192=False)

    @patch("app.services.face_service_client.urllib.request.urlopen")
    def test_missing_model_in_response_raises_error(self, mock_urlopen):
        """Response thiếu trường 'model' -> phải báo lỗi, không tự suy đoán."""
        mock_urlopen.return_value = _FakeHTTPResponse(
            {
                "dim": 512,
                "embedding": _unit_vector(512),
            }
        )
        client = FaceServiceClient(base_url="http://face-service:8000")
        with self.assertRaises(FaceServiceModelMismatchError):
            client.extract_embeddings(self.SAMPLE_IMAGE, model="mbf", include_192=False)

    @patch("app.services.face_service_client.urllib.request.urlopen")
    def test_wrong_vector_dimensions_and_nan_rejected(self, mock_urlopen):
        client = FaceServiceClient(base_url="http://face-service:8000")

        # Sai chiều 512
        mock_urlopen.return_value = _FakeHTTPResponse(
            {"model": "mbf", "dim": 512, "embedding": [0.1] * 256}
        )
        with self.assertRaises(FaceServiceError):
            client.extract_embeddings(self.SAMPLE_IMAGE, model="mbf", include_192=False)

        # Sai chiều 192
        mock_urlopen.return_value = _FakeHTTPResponse(
            {
                "model": "mbf",
                "dim": 512,
                "embedding": _unit_vector(512),
                "dim_192": 192,
                "embedding_192": [0.1] * 100,
            }
        )
        with self.assertRaises(FaceServiceError):
            client.extract_embeddings(self.SAMPLE_IMAGE, model="mbf", include_192=True)

        # Vector toàn 0
        mock_urlopen.return_value = _FakeHTTPResponse(
            {"model": "mbf", "dim": 512, "embedding": [0.0] * 512}
        )
        with self.assertRaises(FaceServiceError):
            client.extract_embeddings(self.SAMPLE_IMAGE, model="mbf", include_192=False)

        # Giá trị NaN trong validate_vector
        nan_vec = _unit_vector(512)
        nan_vec[0] = float("nan")
        with self.assertRaises(FaceServiceError):
            FaceServiceClient.validate_vector(nan_vec, 512)

    # ------------------------------------------------------------------
    # 4. Task 5 & 6: Xử lý lỗi 422, API key (401/403), 400/413, Timeout, 5xx
    # ------------------------------------------------------------------
    @patch("app.services.face_service_client.urllib.request.urlopen")
    def test_http_422_error_classification(self, mock_urlopen):
        client = FaceServiceClient(base_url="http://face-service:8000")

        # 422 FastAPI - Nhiều khuôn mặt (KHÔNG được nhận nhầm là NoFace!)
        mock_urlopen.side_effect = _http_error(
            422,
            {"detail": "Ảnh có nhiều hơn một khuôn mặt (phát hiện 2 khuôn mặt)."},
        )
        with self.assertRaises(MultipleFacesDetectedError):
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")

        # 422 JSON chuẩn - MULTIPLE_FACES
        mock_urlopen.side_effect = _http_error(
            422,
            {"error": {"code": "MULTIPLE_FACES", "message": "Detected 3 faces"}},
        )
        with self.assertRaises(MultipleFacesDetectedError):
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")

        # 422 FastAPI - Không có mặt
        mock_urlopen.side_effect = _http_error(
            422,
            {"detail": "Không phát hiện được khuôn mặt hợp lệ trong ảnh"},
        )
        with self.assertRaises(NoFaceDetectedError):
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")

        # 422 FastAPI Pydantic - Thiếu / sai tham số model
        mock_urlopen.side_effect = _http_error(
            422,
            {
                "detail": [
                    {
                        "loc": ["query", "model"],
                        "msg": "Input should be 'mbf' or 'r50'",
                        "type": "literal_error",
                    }
                ]
            },
        )
        with self.assertRaises(InvalidModelError):
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")

        # 422 lỗi chất lượng khác -> FaceServiceError (không gộp bừa vào NoFace)
        mock_urlopen.side_effect = _http_error(
            422,
            {"code": "BLURRY", "message": "Ảnh bị mờ. Vui lòng chụp lại."},
        )
        with self.assertRaises(FaceServiceError) as ctx:
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")
        self.assertNotIsInstance(ctx.exception, NoFaceDetectedError)

    @patch("app.services.face_service_client.urllib.request.urlopen")
    def test_api_key_timeout_and_unavailable_errors(self, mock_urlopen):
        client = FaceServiceClient(base_url="http://face-service:8000", timeout=2.0, api_key="wrong")

        # 401 API Key sai
        mock_urlopen.side_effect = _http_error(401, {"detail": "API key không hợp lệ"})
        with self.assertRaises(FaceServiceAuthError):
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")

        # 403 Forbidden
        mock_urlopen.side_effect = _http_error(403, {"detail": "Forbidden"})
        with self.assertRaises(FaceServiceAuthError):
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")

        # 400 / 413 ảnh lỗi
        mock_urlopen.side_effect = _http_error(400, {"detail": "File ảnh rỗng"})
        with self.assertRaises(InvalidImageFormatError):
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")

        mock_urlopen.side_effect = _http_error(413, {"detail": "Ảnh vượt quá 10 MB"})
        with self.assertRaises(InvalidImageFormatError):
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")

        # 503 service unavailable
        mock_urlopen.side_effect = _http_error(503, {"detail": "Service unavailable"})
        with self.assertRaises(FaceServiceUnavailableError):
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")

        # socket.timeout / TimeoutError
        mock_urlopen.side_effect = socket.timeout("timed out")
        with self.assertRaises(FaceServiceTimeoutError):
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")

        mock_urlopen.side_effect = urllib.error.URLError(socket.timeout("timed out"))
        with self.assertRaises(FaceServiceTimeoutError):
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")

        # Connection refused
        mock_urlopen.side_effect = urllib.error.URLError(ConnectionRefusedError("Connection refused"))
        with self.assertRaises(FaceServiceUnavailableError):
            client.extract_embedding(self.SAMPLE_IMAGE, model="mbf")

    # ------------------------------------------------------------------
    # 5. Chế độ MOCK (chỉ dành cho unit test) & Cosine Similarity
    # ------------------------------------------------------------------
    def test_mock_only_for_unit_tests_and_model_separation(self):
        client = FaceServiceClient(mock=True)
        res_mbf = client.extract_embeddings(self.SAMPLE_IMAGE, model="mbf", include_192=True)
        res_r50 = client.extract_embeddings(self.SAMPLE_IMAGE, model="r50", include_192=True)

        self.assertEqual(res_mbf["model"], "mbf")
        self.assertEqual(res_r50["model"], "r50")
        self.assertEqual(len(res_mbf["embedding"]), 512)
        self.assertEqual(len(res_mbf["embedding_192"]), 192)
        # Vector sinh bởi MBF và R50 khác không gian nhau
        self.assertNotEqual(res_mbf["embedding"], res_r50["embedding"])

        l2_norm = math.sqrt(sum(x * x for x in res_mbf["embedding"]))
        self.assertAlmostEqual(l2_norm, 1.0, places=2)

    def test_invalid_image_input_rejected_locally(self):
        client = FaceServiceClient(mock=True)
        with self.assertRaises(InvalidImageFormatError):
            client.extract_embedding(b"")
        with self.assertRaises(InvalidImageFormatError):
            client.extract_embedding(b"too_short")

    def test_cosine_similarity_and_threshold(self):
        v1 = [1.0, 0.0] + [0.0] * 510
        v2 = [0.0, 1.0] + [0.0] * 510
        self.assertEqual(FaceServiceClient.compute_similarity(v1, v2), 0.0)
        self.assertFalse(FaceServiceClient.is_match(v1, v2, model="mbf"))

        v3 = [0.5, 0.5] + [0.0] * 510
        self.assertAlmostEqual(FaceServiceClient.compute_similarity(v3, v3), 1.0, places=3)
        self.assertTrue(FaceServiceClient.is_match(v3, v3, model="mbf"))

    def test_singleton(self):
        c1 = get_face_service_client()
        c2 = get_face_service_client()
        self.assertIs(c1, c2)


class TestFaceServiceRealIntegration(unittest.TestCase):
    """
    Task 6: Test kết nối Face Service THẬT (KHÔNG dùng MOCK).
    Chạy khi bật Face Service container và đặt biến môi trường:
      FACE_SERVICE_RUN_LIVE_TESTS=1 FACE_SERVICE_URL=http://localhost:8001
    """

    @classmethod
    def setUpClass(cls):
        if os.getenv("FACE_SERVICE_RUN_LIVE_TESTS", "").lower() not in ("1", "true", "yes"):
            raise unittest.SkipTest(
                "Bỏ qua test live: đặt FACE_SERVICE_RUN_LIVE_TESTS=1 và FACE_SERVICE_URL để chạy test thật."
            )
        cls.base_url = (os.getenv("FACE_SERVICE_URL") or "http://localhost:8001").strip()
        cls.sample_path = (
            Path(__file__).resolve().parents[2]
            / "Face-service"
            / "dataset"
            / "Person1"
            / "AnhChinhDien.jpg"
        )
        if not cls.sample_path.is_file():
            raise unittest.SkipTest(f"Không tìm thấy ảnh mẫu thật tại {cls.sample_path}")

    def test_live_health_and_mbf_embedding(self):
        client = FaceServiceClient(base_url=self.base_url, mock=False)
        health = client.health_check()
        self.assertEqual(health.get("status"), "ok")

        img_bytes = self.sample_path.read_bytes()
        res = client.extract_embeddings(img_bytes, filename="AnhChinhDien.jpg", model="mbf", include_192=True)
        self.assertEqual(res["model"], "mbf")
        self.assertEqual(len(res["embedding"]), 512)
        self.assertEqual(len(res["embedding_192"]), 192)

    def test_live_invalid_image_bytes(self):
        client = FaceServiceClient(base_url=self.base_url, mock=False)
        corrupted = b"not_a_real_jpeg_image_data_payload" * 10
        with self.assertRaises(InvalidImageFormatError):
            client.extract_embeddings(corrupted, filename="corrupt.jpg", model="mbf", include_192=False)

    def test_live_timeout_handling(self):
        client = FaceServiceClient(base_url=self.base_url, timeout=0.0001, mock=False)
        img_bytes = self.sample_path.read_bytes()
        with self.assertRaises((FaceServiceTimeoutError, FaceServiceUnavailableError)):
            client.extract_embeddings(img_bytes, filename="AnhChinhDien.jpg", model="mbf", include_192=False)
>>>>>>> origin/dtk


if __name__ == "__main__":
    unittest.main()
