"""No live database, network, or real student images."""
import base64
import io
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from app.repositories.sync_repository import SyncRepository as Repo
from app.services.student_photo_service import StudentPhotoService as Photos
from app.services.face_service_client import FaceServiceClient, FaceServiceError


class AvatarRetryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for ctx in (
            patch.dict(os.environ, STUDENT_PHOTO_DIR=tmp.name),
            patch.object(Repo, "_ensure_photo_not_duplicate"),
            patch.object(Repo, "_ensure_face_not_duplicate_same_model"),
        ):
            ctx.start()
            self.addCleanup(ctx.stop)
        client = patch("app.services.face_service_client.get_face_service_client")
        self.client = client.start().return_value
        self.addCleanup(client.stop)
        self.client.mock = False
        self.client.extract_embeddings.return_value = {
            "model": "mbf", "embedding": [0.2]*512, "embedding_192": [0.1]*192,
        }
        buf = io.BytesIO()
        image = Image.fromarray(np.random.default_rng(7).integers(
            0, 256, (240, 300, 3), dtype=np.uint8))
        image.save(buf, "JPEG", quality=95)
        self.raw = buf.getvalue()
        (Photos._upload_directory() / "original.jpg").write_bytes(self.raw)
        self.row = SimpleNamespace(
            student_id="LOCAL", photo_path="original.jpg",
            photo_sha256=Photos.compute_sha256(self.raw),
            face_embedding=np.ones(192, dtype=np.float32),
            face_embedding_512=np.ones(512, dtype=np.float32),
            face_embedding_512_model="mbf",
        )

    def push(self, data):
        Repo._process_student_offline_photo(self.row, base64.b64encode(data).decode())

    def test_original_and_pull_replay(self):
        self.push(self.raw)
        self.push(base64.b64decode(Photos.read_photo_as_base64("original.jpg")))
        self.client.extract_embeddings.assert_not_called()
        self.assertEqual(self.row.photo_path, "original.jpg")

    def test_new_photo_and_retry(self):
        buf = io.BytesIO()
        Image.open(io.BytesIO(self.raw)).transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(buf, "PNG")
        data = buf.getvalue()
        self.push(data)
        saved = Photos.read_photo(self.row.photo_path)
        self.assertEqual(saved, self.client.extract_embeddings.call_args.args[0])
        self.assertEqual(Photos.compute_sha256(saved), self.row.photo_sha256)
        self.push(data)
        self.push(base64.b64decode(Photos.read_photo_as_base64(self.row.photo_path)))
        self.client.extract_embeddings.assert_called_once()

    def test_bad_vector_reextracts(self):
        self.row.face_embedding_512[0] = np.nan
        self.push(self.raw)
        self.client.extract_embeddings.assert_called_once()

    def test_validation_still_strict(self):
        for v in (np.ones(191), np.zeros(192), np.ones((192, 1)), np.full(192, np.inf)):
            with self.assertRaises(FaceServiceError):
                FaceServiceClient.validate_vector(v, 192)

    def test_failure_keeps_old_photo(self):
        self.client.extract_embeddings.side_effect = FaceServiceError("offline")
        self.row.face_embedding = None
        with self.assertRaises(ValueError):
            self.push(self.raw)
        self.assertEqual(self.row.photo_path, "original.jpg")
