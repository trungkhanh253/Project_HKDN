import argparse
import json
import math
import mimetypes
import os
import uuid

from itertools import combinations
from urllib.request import Request, urlopen
from sqlalchemy import or_
from app import create_app, db
from app.models import Student
from app.services.student_photo_service import (
    StudentPhotoService,
)

def extract_mbf(image_bytes, filename, model="mbf"):
    base_url = os.getenv(
        "FACE_SERVICE_URL",
        "http://face-service:8000",
    ).rstrip("/")

    url = (
        f"{base_url}/v1/embeddings"
        f"?model={model}&include_192=false"
    )

    boundary = uuid.uuid4().hex

    content_type = (
        mimetypes.guess_type(filename)[0]
        or "image/jpeg"
    )

    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; '
        f'name="file"; filename="face'
        f'{os.path.splitext(filename)[1]}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8")

    body += image_bytes

    body += (
        f"\r\n--{boundary}--\r\n"
    ).encode("utf-8")

    headers = {
        "Content-Type":
            f"multipart/form-data; boundary={boundary}"
    }

    api_key = os.getenv("FACE_SERVICE_API_KEY")

    if api_key:
        headers["X-API-Key"] = api_key

    request = Request(
        url,
        data=body,
        headers=headers,
        method="POST",
    )

    timeout = float(
        os.getenv("FACE_SERVICE_TIMEOUT", "15")
    )

    with urlopen(request, timeout=timeout) as response:
        data = json.loads(
            response.read().decode("utf-8")
        )

    print("Request URL:", url)
    print("Requested model:", model)
    print("Returned model:", data.get("model"))
    print("Response keys:", list(data.keys()))
    print("Returned dimension:", data.get("dim"))

    if data.get("model") != model:
        raise ValueError(
            f"Yêu cầu model={model}, "
            f"nhưng Face Service trả về model={data.get('model')}"
        )

    vector = data.get("embedding")

    if (
        data.get("dim") != 512
        or not isinstance(vector, list)
        or len(vector) != 512
    ):
        raise ValueError("Vector không đủ 512 chiều.")

    vector = [float(value) for value in vector]

    if not all(math.isfinite(x) for x in vector):
        raise ValueError("Vector chứa giá trị không hợp lệ.")

    norm = math.sqrt(sum(x * x for x in vector))

    if norm <= 0 or not math.isfinite(norm):
        raise ValueError("Vector có norm không hợp lệ.")

    return vector


def cosine_similarity(vector_a, vector_b):
    dot = sum(
        a * b
        for a, b in zip(vector_a, vector_b)
    )

    norm_a = math.sqrt(
        sum(a * a for a in vector_a)
    )

    norm_b = math.sqrt(
        sum(b * b for b in vector_b)
    )

    return dot / (norm_a * norm_b)

def main(apply=False):
    app = create_app()

    with app.app_context():

        print(
            "Database:",
            db.engine.url.database
        )

        threshold = float(
            os.getenv(
                "FACE_DUPLICATE_THRESHOLD",
                "0.40"
            )
        )

        if not 0 < threshold <= 1:
            raise ValueError("Threshold không hợp lệ.")

        students = (
            Student.query
            .filter(
                Student.deleted_at.is_(None),
                Student.face_embedding_512.isnot(None),
                or_(
                    Student.face_embedding_512_model.is_(None),
                    Student.face_embedding_512_model == "r50",
                ),
            )
            .order_by(Student.student_id)
            .all()
        )

        print("Tổng sinh viên cần chuyển:", len(students))

        candidates = []
        failed = []
        duplicates = []

        # 1. Trích xuất vector MBF mới
        for student in students:

            try:
                if not student.photo_path:
                    raise ValueError("Thiếu ảnh mẫu.")

                image_bytes = (
                    StudentPhotoService.read_photo(
                        student.photo_path
                    )
                )

                vector = extract_mbf(
                    image_bytes,
                    student.photo_path,
                )

                candidates.append(
                    (student, vector)
                )

                print(
                    "[OK]",
                    student.student_id
                )

            except Exception as exc:
                failed.append(student.student_id)

                print(
                    "[FAILED]",
                    student.student_id,
                    type(exc).__name__,
                    str(exc)
                )

        # 2. Kiểm tra trùng khuôn mặt
        for first, second in combinations(
            candidates, 2
        ):
            student_a, vector_a = first
            student_b, vector_b = second

            score = cosine_similarity(
                vector_a,
                vector_b
            )

            if score >= threshold:
                duplicates.append(
                    (
                        student_a.student_id,
                        student_b.student_id,
                        score,
                    )
                )

                print(
                    "[DUPLICATE]",
                    student_a.student_id,
                    student_b.student_id,
                    round(score, 4),
                )
        # Kiểm tra trùng với sinh viên đã có MBF
        existing_mbf_students = (
            Student.query
            .filter(
                Student.deleted_at.is_(None),
                Student.face_embedding_512.isnot(None),
                Student.face_embedding_512_model == "mbf",
            )
            .all()
        )

        for student, vector in candidates:
            for existing in existing_mbf_students:

                if student.student_id == existing.student_id:
                    continue

                score = cosine_similarity(
                    vector,
                    existing.face_embedding_512,
                )

                if score >= threshold:
                    duplicates.append(
                        (
                            student.student_id,
                            existing.student_id,
                            score,
                        )
                    )

                    print(
                        "[DUPLICATE]",
                        student.student_id,
                        existing.student_id,
                        round(score, 4),
                    )
        # 3. Tổng kết
        print("-----------------------------")
        print("Tổng:", len(students))
        print("Trích xuất được:", len(candidates))
        print("Thất bại:", len(failed))
        print("Cặp nghi trùng:", len(duplicates))
        print("-----------------------------")

        # Không ghi dữ liệu nếu còn lỗi
        if failed or duplicates:
            db.session.rollback()

            print(
                "Dừng chuyển đổi: "
                "cần xử lý các lỗi trước."
            )

            return 1

        # Chế độ kiểm tra
        if not apply:
            db.session.rollback()

            print(
                "DRY-RUN: "
                "Chưa thay đổi database."
            )

            return 0

        # 4. Ghi vector và model mới
        try:
            for student, vector in candidates:

                student.face_embedding_512 = vector

                student.face_embedding_512_model = (
                    "mbf"
                )

            db.session.commit()

        except Exception:
            db.session.rollback()
            raise

        print(
            "Chuyển đổi thành công:",
            len(candidates)
        )

        return 0


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Cho phép ghi thay đổi vào database",
    )

    args = parser.parse_args()

    raise SystemExit(main(apply=args.apply))