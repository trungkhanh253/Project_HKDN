import io
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image
from werkzeug.datastructures import FileStorage

from app.services.student_registration_service import (
    StudentRegistrationService,
)
from app.services.student_photo_service import (
    StudentPhotoService,
)


def test_update_photo_database_failure(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "STUDENT_PHOTO_DIR",
        str(tmp_path)
    )

    # Tao anh cu
    old_photo = "a" * 32 + ".jpg"
    old_path = tmp_path / old_photo

    Image.new(
        "RGB", (100, 100), "red"
    ).save(old_path, format="JPEG")

    old_content = old_path.read_bytes()

    student = SimpleNamespace(
        student_id="TEST_TV3_001",
        photo_path=old_photo,
        face_embedding=[0.1] * 192,
        face_embedding_512=[0.1] * 512,
<<<<<<< HEAD
=======
        face_embedding_512_model="r50",
>>>>>>> origin/dtk
    )

    # Tao anh moi hop le
    buffer = io.BytesIO()

    Image.new(
        "RGB", (100, 100), "blue"
    ).save(buffer, format="JPEG")

    buffer.seek(0)

    photo = FileStorage(
        stream=buffer,
        filename="new_photo.jpg",
        content_type="image/jpeg",
    )

    module = "app.services.student_registration_service"

    with (
        patch(
            f"{module}.StudentRepository.get_by_id",
            return_value=student
        ),
        patch(
            f"{module}.StudentRepository.find_by_photo_sha256",
            return_value=None
        ),
<<<<<<< HEAD
        patch(
            f"{module}.StudentRepository.find_duplicate_face",
            return_value=None
        ),    
=======
                patch(
            f"{module}.StudentRepository.find_duplicate_face",
            return_value=None
        ),
        patch(
            f"{module}.StudentRepository.has_face_embeddings",
            return_value=False
        ),
>>>>>>> origin/dtk
        patch.object(
            StudentRegistrationService,
            "extract_face_embeddings",
            return_value=(
                [0.2] * 192,
<<<<<<< HEAD
                [0.2] * 512
=======
                [0.2] * 512,
                "mbf",
>>>>>>> origin/dtk
            )
        ),
        patch(
            f"{module}.StudentRepository.update_student",
            side_effect=RuntimeError(
                "Simulated database failure"
            )
        ) as mock_update,
        patch(
            f"{module}.db.session.rollback"
        ) as mock_rollback,
    ):
        with pytest.raises(
            RuntimeError,
            match="Simulated database failure"
        ):
            StudentRegistrationService.update_student_photo(
                "TEST_TV3_001",
                photo
            )

        mock_update.assert_called_once()
        mock_rollback.assert_called_once()

        update_data = mock_update.call_args.args[1]
        new_photo = update_data["photo_path"]
<<<<<<< HEAD
=======
        assert update_data["face_embedding_512_model"] == "mbf"
        assert update_data["face_embedding"] == [0.2] * 192
        assert update_data["face_embedding_512"] == [0.2] * 512
>>>>>>> origin/dtk

        # Anh moi phai bi xoa
        assert new_photo != old_photo
        assert not (tmp_path / new_photo).exists()

    # Anh cu phai duoc giu nguyen
    assert old_path.exists()
    assert old_path.read_bytes() == old_content

    # Khong phat sinh file rac
    assert len(list(tmp_path.iterdir())) == 1

    # Du lieu nhan dien cu khong thay doi
    assert student.photo_path == old_photo
    assert student.face_embedding == [0.1] * 192
<<<<<<< HEAD
    assert student.face_embedding_512 == [0.1] * 512
=======
    assert student.face_embedding_512 == [0.1] * 512
    assert student.face_embedding_512_model == "r50"
>>>>>>> origin/dtk
