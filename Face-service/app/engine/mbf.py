"""ArcFace MobileFaceNet (w600k_mbf.onnx, InsightFace buffalo_s) -> vector 512 chiều đã L2-normalize."""
from __future__ import annotations

import os
from typing import Sequence

import cv2
import numpy as np
import onnxruntime as ort

from ..matching import EMBEDDING_DIM, l2_normalize

MBF_DIM = EMBEDDING_DIM


class MbfRecognizer:
    """Recognizer 512D độc lập sử dụng w600k_mbf.onnx (InsightFace buffalo_s).

    Thông số đã xác minh từ graph ONNX thực tế (PyTorch torch-jit-export):
    - Input : name='input.1', shape=['None', 3, 112, 112], dtype=float32 (RGB, NCHW)
    - Output: name='516', shape=[1, 512], dtype=float32 (chưa L2-normalize trong graph)
    - Preprocessing: (pixel - 127.5) / 127.5 với swapRB=True (BGR -> RGB)
    """

    def __init__(self, model_path: str, providers: Sequence[str]):
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Không tìm thấy model MBF tại: {model_path}")

        self.model_path = model_path
        self.sess = ort.InferenceSession(model_path, providers=list(providers))

        inp = self.sess.get_inputs()[0]
        out = self.sess.get_outputs()[0]
        self.input_name = inp.name
        self.output_name = out.name
        self.input_shape = tuple(inp.shape)
        self.output_shape = tuple(out.shape)

        if len(inp.shape) != 4 or inp.shape[1] != 3 or inp.shape[2] != 112 or inp.shape[3] != 112:
            raise RuntimeError(f"Model MBF có input shape {inp.shape}, kỳ vọng [N, 3, 112, 112]")
        if len(out.shape) < 2 or out.shape[-1] != MBF_DIM:
            raise RuntimeError(f"Model MBF có output shape {out.shape}, kỳ vọng chiều cuối là {MBF_DIM}")

    def embed(self, aligned_bgr_112: np.ndarray) -> np.ndarray:
        """Trích xuất vector 512 chiều L2-normalized từ ảnh khuôn mặt đã căn chỉnh 112x112 (BGR)."""
        if (not isinstance(aligned_bgr_112, np.ndarray)
                or aligned_bgr_112.ndim != 3
                or aligned_bgr_112.shape[2] != 3
                or aligned_bgr_112.size == 0):
            raise ValueError("Ảnh đầu vào cho MBF phải là mảng BGR 3 kênh không rỗng")

        if aligned_bgr_112.shape[:2] != (112, 112):
            aligned_bgr_112 = cv2.resize(aligned_bgr_112, (112, 112), interpolation=cv2.INTER_LINEAR)

        # blobFromImage: BGR -> RGB (swapRB=True), (x - 127.5) / 127.5, NCHW float32
        blob = cv2.dnn.blobFromImage(
            aligned_bgr_112,
            1.0 / 127.5,
            (112, 112),
            (127.5, 127.5, 127.5),
            swapRB=True,
        )
        out = self.sess.run([self.output_name], {self.input_name: blob})[0]
        vec = np.asarray(out, dtype=np.float32).reshape(-1)
        if vec.shape[0] != MBF_DIM:
            raise RuntimeError(f"Model MBF trả về {vec.shape[0]} chiều, kỳ vọng {MBF_DIM}")
        if not np.all(np.isfinite(vec)):
            raise RuntimeError("Embedding MBF chứa giá trị NaN hoặc Inf")

        normed = l2_normalize(vec)
        if not np.all(np.isfinite(normed)):
            raise RuntimeError("Embedding MBF sau L2-normalize chứa giá trị NaN hoặc Inf")
        return normed
