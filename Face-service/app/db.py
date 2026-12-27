"""Lưu vector 512 chiều vào SQLite (float32 BLOB) phân tách theo model identity."""
from __future__ import annotations

import os
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from typing import List, Optional, Tuple

import numpy as np

from .matching import EMBEDDING_DIM, cosine_similarity


class DuplicateFaceError(ValueError):
    pass


SUPPORTED_MODELS = ("r50", "mbf")
DEFAULT_MODEL = "r50"


def normalize_model_name(model: Optional[str]) -> str:
    """Chuẩn hoá và kiểm tra tên model 512D ('r50' hoặc 'mbf')."""
    if model is None or not str(model).strip():
        return DEFAULT_MODEL
    key = str(model).strip().lower()
    if key not in SUPPORTED_MODELS:
        raise ValueError(f"Model 512D không được hỗ trợ: '{model}'. Chỉ hỗ trợ 'r50' hoặc 'mbf'.")
    return key


@dataclass
class FaceRecord:
    id: str
    label: Optional[str]
    embedding: np.ndarray
    det_score: float
    created_at: float
    model: str = DEFAULT_MODEL


class FaceStore:
    def __init__(self, path: str, ttl_seconds: int = 0):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self._ttl = ttl_seconds
        with self._lock:
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS faces(
                       id TEXT PRIMARY KEY,
                       label TEXT,
                       embedding BLOB NOT NULL,
                       det_score REAL,
                       created_at REAL NOT NULL,
                       model TEXT NOT NULL DEFAULT 'r50')"""
            )
            self._migrate_schema_locked()
            self._conn.commit()
        self.purge_expired()

    def _migrate_schema_locked(self) -> None:
        """Migration idempotent: thêm cột model ('r50' mặc định) và index cho DB cũ."""
        cols = {
            row[1]
            for row in self._conn.execute("PRAGMA table_info(faces)").fetchall()
        }
        if "model" not in cols:
            self._conn.execute(
                "ALTER TABLE faces ADD COLUMN model TEXT NOT NULL DEFAULT 'r50'"
            )
        self._conn.execute(
            "UPDATE faces SET model = 'r50' WHERE model IS NULL OR TRIM(model) = ''"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_faces_model ON faces(model)"
        )

    @staticmethod
    def _pack(v: np.ndarray) -> bytes:
        arr = np.asarray(v)
        if arr.dtype.kind not in ("f", "i", "u"):
            raise ValueError(f"Kiểu dữ liệu vector không hợp lệ: {arr.dtype}")
        vec = np.asarray(arr, dtype=np.float32).ravel()
        if vec.shape[0] != EMBEDDING_DIM:
            raise ValueError(f"Vector phải có {EMBEDDING_DIM} chiều, nhận {vec.shape[0]}")
        if not np.all(np.isfinite(vec)):
            raise ValueError("Vector embedding chứa giá trị NaN hoặc Inf")
        return vec.tobytes()

    @staticmethod
    def _unpack(b: bytes) -> np.ndarray:
        expected_bytes = EMBEDDING_DIM * 4
        if len(b) != expected_bytes:
            raise ValueError(f"BLOB embedding không hợp lệ: {len(b)} bytes, kỳ vọng {expected_bytes}")
        vec = np.frombuffer(b, dtype=np.float32).copy()
        if not np.all(np.isfinite(vec)):
            raise ValueError("BLOB embedding trong DB chứa giá trị NaN hoặc Inf")
        return vec

    def add(
        self,
        embedding: np.ndarray,
        label: Optional[str] = None,
        det_score: float = 0.0,
        model: Optional[str] = DEFAULT_MODEL,
        duplicate_threshold: Optional[float] = None,
    ) -> FaceRecord:
        self.purge_expired()
        model_key = normalize_model_name(model)
        rec_id = uuid.uuid4().hex
        now = time.time()
        blob = self._pack(embedding)
        vec = np.asarray(embedding, dtype=np.float32).ravel().copy()
        with self._lock, self._conn:
            if duplicate_threshold is not None:
                self._conn.execute("BEGIN IMMEDIATE")
                rows = self._conn.execute("SELECT embedding FROM faces WHERE model=?", (model_key,))
                if any(cosine_similarity(vec, self._unpack(row[0])) >= duplicate_threshold for row in rows):
                    raise DuplicateFaceError("DUPLICATE_FACE")
            self._conn.execute(
                "INSERT INTO faces(id,label,embedding,det_score,created_at,model) VALUES (?,?,?,?,?,?)",
                (rec_id, label, blob, det_score, now, model_key),
            )
            self._conn.commit()
        return FaceRecord(rec_id, label, vec, det_score, now, model_key)

    def get(self, rec_id: str) -> Optional[FaceRecord]:
        self.purge_expired()
        with self._lock:
            row = self._conn.execute(
                "SELECT id,label,embedding,det_score,created_at,model FROM faces WHERE id=?",
                (rec_id,),
            ).fetchone()
        return self._row(row) if row else None

    def delete(self, rec_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM faces WHERE id=?", (rec_id,))
            self._conn.commit()
        return cur.rowcount > 0

    def list(
        self,
        limit: int = 100,
        offset: int = 0,
        model: Optional[str] = None,
    ) -> List[FaceRecord]:
        self.purge_expired()
        if model is not None:
            model_key = normalize_model_name(model)
            sql = (
                "SELECT id,label,embedding,det_score,created_at,model FROM faces "
                "WHERE model=? ORDER BY created_at DESC LIMIT ? OFFSET ?"
            )
            params: tuple = (model_key, limit, offset)
        else:
            sql = (
                "SELECT id,label,embedding,det_score,created_at,model FROM faces "
                "ORDER BY created_at DESC LIMIT ? OFFSET ?"
            )
            params = (limit, offset)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row(r) for r in rows]

    def count(self, model: Optional[str] = None) -> int:
        if model is not None:
            model_key = normalize_model_name(model)
            sql = "SELECT COUNT(*) FROM faces WHERE model=?"
            params: tuple = (model_key,)
        else:
            sql = "SELECT COUNT(*) FROM faces"
            params = ()
        with self._lock:
            return self._conn.execute(sql, params).fetchone()[0]

    def gallery(self, model: Optional[str] = DEFAULT_MODEL) -> Tuple[List[Tuple[str, Optional[str]]], np.ndarray]:
        """Trả về ([(id,label)], ma trận N×512) lọc theo model identity phục vụ tìm kiếm 1:N."""
        self.purge_expired()
        model_key = normalize_model_name(model)
        with self._lock:
            rows = self._conn.execute(
                "SELECT id,label,embedding FROM faces WHERE model=?",
                (model_key,),
            ).fetchall()
        if not rows:
            return [], np.zeros((0, EMBEDDING_DIM), dtype=np.float32)
        meta = [(r[0], r[1]) for r in rows]
        mat = np.stack([self._unpack(r[2]) for r in rows])
        return meta, mat

    def purge_expired(self) -> int:
        if self._ttl <= 0:
            return 0
        with self._lock:
            cur = self._conn.execute("DELETE FROM faces WHERE created_at < ?", (time.time() - self._ttl,))
            self._conn.commit()
        return cur.rowcount

    def _row(self, r) -> FaceRecord:
        model_key = normalize_model_name(r[5]) if len(r) > 5 and r[5] else DEFAULT_MODEL
        return FaceRecord(r[0], r[1], self._unpack(r[2]), r[3], r[4], model_key)
