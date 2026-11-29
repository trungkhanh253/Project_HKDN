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


if __name__ == "__main__":
    unittest.main()
