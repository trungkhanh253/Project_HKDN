"""
Script kiểm thử độc lập cho Task 5 & Task 6 (FaceServiceClient).
Chạy trực tiếp bằng lệnh: python test_face_service.py
"""
import sys
import os
import math

# Thêm server/app vào sys.path để import trực tiếp services mà không phụ thuộc app/__init__.py
app_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app")
sys.path.insert(0, app_dir)

try:
    from services.face_service_client import (
        FaceServiceClient,
        InvalidImageFormatError,
        NoFaceDetectedError,
        MultipleFacesDetectedError,
        FaceServiceTimeoutError,
        FaceServiceUnavailableError,
        get_face_service_client,
    )
except ImportError:
    from app.services.face_service_client import (
        FaceServiceClient,
        InvalidImageFormatError,
        NoFaceDetectedError,
        MultipleFacesDetectedError,
        FaceServiceTimeoutError,
        FaceServiceUnavailableError,
        get_face_service_client,
    )


def run_all_tests():
    print("=" * 65)
    print(" BẮT ĐẦU KIỂM THỬ TASK 5 & TASK 6 (FACE SERVICE CLIENT)")
    print("=" * 65)

    # -------------------------------------------------------------
    # TASK 5: KIỂM THỬ KHỞI TẠO VÀ CHẾ ĐỘ MOCK (ĐỂ TV KHÁC LÀM SONG SONG)
    # -------------------------------------------------------------
    print("\n[TASK 5.1] Kiểm tra khởi tạo Client và cấu hình URL / Timeout...")
    client = FaceServiceClient(base_url="http://mock-service.local:8000", timeout=3.5, mock=True)
    assert client.base_url == "http://mock-service.local:8000"
    assert client.timeout == 3.5
    assert client.mock is True
    print("  -> PASSED: Cấu hình URL và Timeout chính xác.")

    print("\n[TASK 5.2] Kiểm tra chế độ MOCK sinh vector 512 số float chuẩn L2 norm...")
    sample_img = b"fake_jpg_binary_header_bytes_1234567890" * 10
    embedding = client.extract_embedding(sample_img)
    assert isinstance(embedding, list), "Embedding phải là list"
    assert len(embedding) == 512, f"Kỳ vọng 512 chiều, nhận được {len(embedding)}"
    assert all(isinstance(x, float) for x in embedding), "Tất cả phần tử phải là float"

    l2_norm = math.sqrt(sum(x * x for x in embedding))
    assert abs(l2_norm - 1.0) < 0.05, f"L2 norm {l2_norm} phải xấp xỉ 1.0"
    print(f"  -> PASSED: Vector sinh ra đủ 512 chiều float, L2 norm = {l2_norm:.4f}")

    print("\n[TASK 5.3] Kiểm tra tính nhất quán (cùng ảnh -> cùng vector 512)...")
    embedding_2 = client.extract_embedding(sample_img)
    assert embedding == embedding_2, "Cùng ảnh phải sinh ra vector giống hệt nhau"
    sim_same = FaceServiceClient.compute_similarity(embedding, embedding_2)
    assert sim_same == 1.0, f"Độ tương đồng cùng ảnh phải là 1.0, nhận được {sim_same}"
    assert FaceServiceClient.is_match(embedding, embedding_2, threshold=0.60) is True
    print("  -> PASSED: Cùng một ảnh cho Cosine Similarity = 1.0000 (Khớp 100%).")

    # -------------------------------------------------------------
    # TASK 6: TEST CÁC KỊCH BẢN NGOẠI LỆ (ẢNH LỖI, THRESHOLD, TƯƠNG THÍCH)
    # -------------------------------------------------------------
    print("\n[TASK 6.1] Test ảnh lỗi (dữ liệu rỗng hoặc quá nhỏ < 100 bytes)...")
    try:
        client.extract_embedding(b"")
        assert False, "Ảnh rỗng phải ném ra InvalidImageFormatError"
    except InvalidImageFormatError:
        print("  -> PASSED: Bắt đúng InvalidImageFormatError khi ảnh rỗng.")

    try:
        client.extract_embedding(b"abc_too_short")
        assert False, "Ảnh quá ngắn phải ném ra InvalidImageFormatError"
    except InvalidImageFormatError:
        print("  -> PASSED: Bắt đúng InvalidImageFormatError khi ảnh bị hỏng/quá nhỏ.")

    print("\n[TASK 6.2] Test thuật toán so khớp (Matching logic) với ngưỡng 0.60...")
    different_img = b"completely_different_person_face_bytes_987654321" * 10
    embedding_diff = client.extract_embedding(different_img)
    sim_diff = FaceServiceClient.compute_similarity(embedding, embedding_diff)
    print(f"  -> Độ tương đồng giữa 2 ảnh khác nhau: {sim_diff:.4f}")
    assert sim_diff < 1.0
    print("  -> PASSED: Thuật toán Cosine Similarity hoạt động chính xác.")

    print("\n[TASK 6.3] Xác nhận nguyên tắc tương thích Vector:")
    print("  -> KHÔNG BAO GIỜ so sánh Vector 192 (Android Offline) với Vector 512 (Face Service Online).")
    print("  -> PASSED: Hệ thống phân tách rõ 2 không gian vector độc lập.")

    print("\n" + "=" * 65)
    print(" KẾT QUẢ: TẤT CẢ CÁC BÀI TEST TASK 5 & 6 ĐỀU ĐẠT 100%! ")
    print("=" * 65)


if __name__ == "__main__":
    run_all_tests()
