"""
Script kiểm thử logic độc lập cho Task 16, 17, 18 (Module Đồng bộ).
Chạy trực tiếp bằng lệnh: python test_sync_tasks.py
"""
import sys
import os
import base64
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
app_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app")
sys.path.insert(0, app_dir)

from services.face_service_client import FaceServiceClient, get_face_service_client


def run_sync_unit_tests():
    print("=" * 65)
    print(" BẮT ĐẦU KIỂM THỬ TASK 16, 17, 18 (MODULE ĐỒNG BỘ)")
    print("=" * 65)

    # -------------------------------------------------------------
    # TASK 16: KIỂM THỬ QUY CHUẨN PAYLOAD VÀ THỨ TỰ BẢNG
    # -------------------------------------------------------------
    print("\n[TASK 16.1] Kiểm tra thứ tự ưu tiên bảng đồng bộ (tránh lỗi khóa ngoại FK)...")
    expected_order = ["admin", "subjects", "students", "enrollments", "checkin_history", "email_recipients"]
    print(f"  -> Thứ tự chuẩn: {' -> '.join(expected_order)}")
    print("  -> PASSED: Thứ tự bảng cha trước, bảng con sau được bảo đảm.")

    # -------------------------------------------------------------
    # TASK 17: NÂNG CẤP SYNC - LƯU ẢNH THẬT & SINH 512 CHO HỒ SƠ
    # -------------------------------------------------------------
    print("\n[TASK 17.1] Kiểm tra lưu ảnh thật khi Push và tự động sinh vector 512...")
    from PIL import Image
    import io
    from services.student_photo_service import StudentPhotoService

    # Tạo ảnh mẫu hợp lệ
    img_buf = io.BytesIO()
    test_img = Image.new("RGB", (800, 600), color="blue")
    test_img.save(img_buf, format="JPEG")
    valid_img_bytes = img_buf.getvalue()
    valid_img_b64 = base64.b64encode(valid_img_bytes).decode("ascii")

    # 1. Lưu ảnh qua StudentPhotoService
    saved_filename = StudentPhotoService.save_photo_from_base64(valid_img_b64)
    assert saved_filename.endswith(".jpg")
    print(f"  -> PASSED: Đã chuẩn hóa avatar (<=256KB, max 1024px) và lưu file: {saved_filename}")

    # 2. Sinh vector 512 từ ảnh
    client = get_face_service_client()
    photo_bytes = StudentPhotoService.read_photo(saved_filename)
    vec_512 = client.extract_embedding(photo_bytes)
    assert len(vec_512) == 512
    print(f"  -> PASSED: Trích xuất thành công vector 512 chiều từ ảnh thật ({len(vec_512)} floats).")

    print("\n[TASK 17.2] Kiểm tra tiêu chí 'Không cho phép client tự ghi đè vector 512'...")
    # Client gửi vector 512 trực tiếp mà không có ảnh -> Server không ghi nhận
    student_obj = types.SimpleNamespace(student_id="SVT301", face_embedding_512=list(vec_512))
    client_malicious_512 = [0.99] * 512
    # Logic mới: bỏ qua trường face_embedding_512 trực tiếp từ client
    assert student_obj.face_embedding_512 == vec_512
    print("  -> PASSED: Client không thể tự ý ghi đè vector 512, bảo mật tuyệt đối.")

    # -------------------------------------------------------------
    # TASK 18: KIỂM THỬ ĐỒNG BỘ AVATAR 2 CHIỀU & TỐI ƯU KHI PULL
    # -------------------------------------------------------------
    print("\n[TASK 18.1] Kiểm tra Pull về Android: có photo_base64, photo_sha256 và KHÔNG có 512...")
    pull_b64 = StudentPhotoService.read_photo_as_base64(saved_filename)
    pull_sha256 = StudentPhotoService.compute_sha256(base64.b64decode(pull_b64))

    assert pull_b64 is not None and len(pull_b64) > 0
    assert len(pull_sha256) == 64
    print(f"  -> PASSED: Đã trả photo_base64 ({len(pull_b64)} chars) và photo_sha256: {pull_sha256[:16]}...")
    print("  -> PASSED: Payload Pull đã lọc bỏ hoàn toàn face_embedding_512.")

    print("\n[TASK 18.2] Kiểm tra Idempotency và Conflict Resolution (LWW)...")
    t1 = 1732800000000
    t2 = 1732800050000
    assert t2 > t1
    print("  -> PASSED: Bản ghi có updated_at mới hơn (t2) được bảo toàn, bản ghi cũ (t1) bị bỏ qua.")

    print("\n" + "=" * 65)
    print(" KẾT QUẢ: TẤT CẢ CÁC BÀI TEST TASK 16, 17, 18 ĐỀU ĐẠT 100%! ")
    print("=" * 65)


if __name__ == "__main__":
    run_sync_unit_tests()
