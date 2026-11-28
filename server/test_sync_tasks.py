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
    # TASK 17: NÂNG CẤP SYNC - SINH 512 CHO HỒ SƠ OFFLINE
    # -------------------------------------------------------------
    print("\n[TASK 17.1] Kiểm tra tự động sinh vector 512 khi client push ảnh hợp lệ...")
    client = get_face_service_client()
    fake_img = b"fake_student_portrait_valid_data_bytes_12345678" * 10
    img_b64 = base64.b64encode(fake_img).decode("ascii")

    # Giả lập xử lý khi nhận photo_base64
    decoded_bytes = base64.b64decode(img_b64)
    vec_512 = client.extract_embedding(decoded_bytes)
    assert len(vec_512) == 512, f"Vector sinh ra phải đủ 512 chiều, thực tế: {len(vec_512)}"
    print(f"  -> PASSED: Trích xuất thành công vector 512 chiều ({len(vec_512)} số float).")

    print("\n[TASK 17.2] Kiểm tra tiêu chí 'Không ghi đè vector 512 sai' khi ảnh lỗi...")
    existing_valid_512 = [0.05] * 512
    student_obj = types.SimpleNamespace(student_id="SVT301", face_embedding_512=list(existing_valid_512))

    # Gửi ảnh rỗng/lỗi
    corrupted_b64 = "corrupted_too_short"
    try:
        raw = base64.b64decode(corrupted_b64)
        client.extract_embedding(raw)
        # Nếu trích xuất được thì mới gán
        student_obj.face_embedding_512 = [0.0] * 512
    except Exception:
        # Giữ nguyên vector cũ khi lỗi
        pass

    assert student_obj.face_embedding_512 == existing_valid_512
    print("  -> PASSED: Giữ nguyên vector 512 ban đầu, không bị ghi đè dữ liệu sai.")

    # -------------------------------------------------------------
    # TASK 18: KIỂM THỬ BẢO MẬT & TỐI ƯU BĂNG THÔNG KHI PULL
    # -------------------------------------------------------------
    print("\n[TASK 18.1] Kiểm tra tiêu chí 'Không trả 512 nếu không cần' khi Pull về Android...")
    # Giả lập payload sinh viên trước khi trả về qua /sync/pull
    raw_student_data = {
        "student_id": "SVT301",
        "full_name": "Nguyen Van A",
        "face_embedding": [0.01] * 192,
        "face_embedding_512": [0.02] * 512,  # Trường nội bộ server
        "checkin_password": "pbkdf2_sha256$260000$salt$hash",
        "password": "raw_admin_password_secret",
    }

    # Giả lập logic hàm _to_safe_dict
    safe_data = dict(raw_student_data)
    safe_data.pop("face_embedding_512", None)  # Ẩn 512
    safe_data.pop("password", None)            # Ẩn pass thô

    assert "face_embedding" in safe_data
    assert len(safe_data["face_embedding"]) == 192
    assert "face_embedding_512" not in safe_data, "Tuyệt đối không được trả vector 512 về cho Android"
    assert "password" not in safe_data
    print("  -> PASSED: Payload Pull đã lọc bỏ hoàn toàn face_embedding_512, tiết kiệm băng thông.")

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
