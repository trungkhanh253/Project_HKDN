"""
Script đo đạc & hiệu chỉnh ngưỡng (Threshold Calibration) cho Face-service (512D).

Hoạt động độc lập trong  Face-service:
- Mặc định gọi HTTP tới Face-service (`POST /v1/embeddings`) tại `http://localhost:8000`.
- Hoặc truyền `--local` để chạy trực tiếp bằng `FaceEngine` trong Python.
- Quét thư mục `dataset/` (mỗi người 1 thư mục con), tính Cosine Similarity cho mọi cặp
  Cùng người (Genuine) và Khác người (Impostor), tìm vùng ngưỡng an toàn (FAR=0, FRR=0),
  điểm EER, và phân tích margin 1:N.
- Xuất báo cáo chi tiết trong `reports/calibration_result_512.json`.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.matching import l2_normalize  # noqa: E402

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def extract_via_http(
    img_path: Path,
    base_url: str,
    api_key: str,
    detector: Optional[str] = None,
    timeout: float = 15.0,
) -> np.ndarray:
    """Gửi ảnh sang endpoint POST /v1/embeddings của Face-service để lấy vector 512D."""
    url = f"{base_url.rstrip('/')}/v1/embeddings"
    if detector:
        url += f"?detector={detector}"

    image_bytes = img_path.read_bytes()
    content_type = mimetypes.guess_type(img_path.name)[0] or "image/jpeg"
    boundary = f"----FaceServiceBoundary{uuid.uuid4().hex}"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{img_path.name}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8") + image_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Content-Length": str(len(body)),
    }
    if api_key:
        headers["X-API-Key"] = api_key

    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"HTTP {exc.code}: {err_body}") from exc

    emb = data.get("embedding")
    if not isinstance(emb, list) or len(emb) != 512:
        raise ValueError(f"Vector trả về không hợp lệ (len={len(emb) if isinstance(emb, list) else None})")
    return l2_normalize(np.asarray(emb, dtype=np.float32))


def load_dataset_embeddings(
    dataset_dir: Path,
    base_url: str,
    api_key: str,
    detector: Optional[str] = None,
    use_local: bool = False,
) -> Tuple[Dict[str, List[Tuple[str, np.ndarray]]], List[Tuple[str, str]]]:
    """Trích xuất vector 512D cho toàn bộ ảnh hợp lệ trong dataset."""
    by_person: Dict[str, List[Tuple[str, np.ndarray]]] = {}
    failed: List[Tuple[str, str]] = []

    engine = None
    read_image = None
    if use_local:
        from app.config import Settings
        from app.engine import FaceEngine
        from app.engine.image import read_image as _read_image

        engine = FaceEngine(Settings())
        read_image = _read_image

    person_dirs = sorted([p for p in dataset_dir.iterdir() if p.is_dir()], key=lambda p: p.name)
    for person_dir in person_dirs:
        image_files = sorted(
            [f for f in person_dir.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS],
            key=lambda f: f.name,
        )
        vectors: List[Tuple[str, np.ndarray]] = []
        for img_path in image_files:
            try:
                if use_local:
                    img = read_image(str(img_path))
                    res = engine.extract(img)
                    vec = l2_normalize(np.asarray(res.embedding, dtype=np.float32))
                else:
                    vec = extract_via_http(img_path, base_url=base_url, api_key=api_key, detector=detector)
                vectors.append((img_path.name, vec))
            except Exception as exc:
                failed.append((f"{person_dir.name}/{img_path.name}", str(exc)))
        if vectors:
            by_person[person_dir.name] = vectors

    return by_person, failed


def compute_pair_scores(
    by_person: Dict[str, List[Tuple[str, np.ndarray]]],
) -> Tuple[np.ndarray, np.ndarray]:
    """Tính Cosine Similarity cho tất cả cặp Genuine (cùng người) và Impostor (khác người)."""
    genuine_scores: List[float] = []
    impostor_scores: List[float] = []

    persons = sorted(by_person.keys())
    for person in persons:
        vecs = [v for _, v in by_person[person]]
        for i in range(len(vecs)):
            for j in range(i + 1, len(vecs)):
                sim = float(np.clip(np.dot(vecs[i], vecs[j]), -1.0, 1.0))
                genuine_scores.append(sim)

    for i in range(len(persons)):
        vecs_a = [v for _, v in by_person[persons[i]]]
        for j in range(i + 1, len(persons)):
            vecs_b = [v for _, v in by_person[persons[j]]]
            mat_a = np.vstack(vecs_a)
            mat_b = np.vstack(vecs_b)
            sims = np.clip(mat_a @ mat_b.T, -1.0, 1.0).ravel()
            impostor_scores.extend(sims.tolist())

    return np.asarray(genuine_scores, dtype=np.float32), np.asarray(impostor_scores, dtype=np.float32)


def evaluate_thresholds(
    genuine: np.ndarray,
    impostor: np.ndarray,
    start: float = 0.10,
    end: float = 0.90,
    step: float = 0.01,
) -> List[dict]:
    """Quét ngưỡng và tính FAR, FRR, Accuracy tại từng mức ngưỡng."""
    rows: List[dict] = []
    total_gen = len(genuine)
    total_imp = len(impostor)
    total_all = total_gen + total_imp

    thresholds = np.round(np.arange(start, end + step / 2.0, step), 4)
    for thr in thresholds:
        false_accepts = int(np.sum(impostor >= thr))
        false_rejects = int(np.sum(genuine < thr))
        true_accepts = total_gen - false_rejects
        true_rejects = total_imp - false_accepts

        far = false_accepts / total_imp if total_imp else 0.0
        frr = false_rejects / total_gen if total_gen else 0.0
        acc = (true_accepts + true_rejects) / total_all if total_all else 0.0

        rows.append({
            "threshold": float(thr),
            "far": far,
            "frr": frr,
            "accuracy": acc,
            "false_accepts": false_accepts,
            "false_rejects": false_rejects,
        })
    return rows


def evaluate_1toN_margins(by_person: Dict[str, List[Tuple[str, np.ndarray]]]) -> dict:
    """Giả lập nhận diện 1:N: lấy ảnh đầu của mỗi người làm mẫu, các ảnh còn lại làm Probe."""
    persons = sorted([p for p, items in by_person.items() if len(items) >= 2])
    if len(persons) < 2:
        return {"probes": 0, "top1_correct": 0, "top1_accuracy": 0.0, "min_top1_score": None, "min_margin": None, "mean_margin": None}

    gallery = np.vstack([by_person[p][0][1] for p in persons])
    correct = 0
    total = 0
    margins: List[float] = []
    top1_scores: List[float] = []

    for idx, person in enumerate(persons):
        for _, probe_vec in by_person[person][1:]:
            sims = np.clip(gallery @ probe_vec, -1.0, 1.0)
            order = np.argsort(-sims)
            best_idx = int(order[0])
            second_idx = int(order[1])
            s1 = float(sims[best_idx])
            s2 = float(sims[second_idx])
            total += 1
            if best_idx == idx:
                correct += 1
                top1_scores.append(s1)
                margins.append(s1 - s2)

    return {
        "probes": total,
        "top1_correct": correct,
        "top1_accuracy": (correct / total) if total else 0.0,
        "min_top1_score": float(min(top1_scores)) if top1_scores else None,
        "min_margin": float(min(margins)) if margins else None,
        "mean_margin": float(np.mean(margins)) if margins else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Đo và hiệu chỉnh ngưỡng matching 512D cho Face-service.")
    parser.add_argument("--dataset", default=str(ROOT_DIR / "dataset"), help="Thư mục dataset (mặc định: ./dataset)")
    parser.add_argument("--url", default=os.getenv("FACE_SERVICE_URL", "http://localhost:8000"), help="URL Face-service")
    parser.add_argument("--api-key", default=os.getenv("API_KEY", "my-secret-key-2026"), help="X-API-Key")
    parser.add_argument("--detector", default=None, help="retinaface hoặc scrfd")
    parser.add_argument("--local", action="store_true", help="Chạy trực tiếp FaceEngine cục bộ không cần HTTP")
    parser.add_argument("--out", default=str(ROOT_DIR / "reports" / "calibration_result_512.json"), help="File JSON kết quả")
    args = parser.parse_args()

    dataset_dir = Path(args.dataset)
    if not dataset_dir.is_dir():
        raise SystemExit(f"Không tìm thấy thư mục dataset: {dataset_dir}")

    print(f"Đang trích xuất vector 512D từ dataset: {dataset_dir}")
    print(f"Chế độ: {'Local FaceEngine' if args.local else f'HTTP ({args.url})'}")

    by_person, failed = load_dataset_embeddings(
        dataset_dir,
        base_url=args.url,
        api_key=args.api_key,
        detector=args.detector,
        use_local=args.local,
    )
    total_ok = sum(len(v) for v in by_person.values())
    print(f"Tổng số người: {len(by_person)} | Ảnh thành công: {total_ok} | Lỗi: {len(failed)}")
    if failed:
        for name, err in failed:
            print(f"  - Lỗi {name}: {err}")

    genuine, impostor = compute_pair_scores(by_person)
    if len(genuine) == 0 or len(impostor) == 0:
        raise SystemExit("Không đủ cặp ảnh Genuine/Impostor để tính ngưỡng.")

    print(f"\nGenuine ({len(genuine)} cặp): min={genuine.min():.4f}, mean={genuine.mean():.4f}, max={genuine.max():.4f}")
    print(f"Impostor ({len(impostor)} cặp): min={impostor.min():.4f}, mean={impostor.mean():.4f}, max={impostor.max():.4f}")

    rows = evaluate_thresholds(genuine, impostor)
    eer_row = min(rows, key=lambda r: (abs(r["far"] - r["frr"]), -r["accuracy"]))
    best_acc_row = max(rows, key=lambda r: (r["accuracy"], -r["far"]))
    far_1pct_rows = [r for r in rows if r["far"] <= 0.01]
    far_1pct_row = min(far_1pct_rows, key=lambda r: (r["frr"], r["threshold"])) if far_1pct_rows else None
    far_0_rows = [r for r in rows if r["far"] == 0.0]
    far_0_row = min(far_0_rows, key=lambda r: (r["frr"], r["threshold"])) if far_0_rows else None

    zero_error_rows = [r for r in rows if r["far"] == 0.0 and r["frr"] == 0.0]
    safe_min = zero_error_rows[0]["threshold"] if zero_error_rows else float(eer_row["threshold"])
    safe_max = zero_error_rows[-1]["threshold"] if zero_error_rows else float(eer_row["threshold"])
    midpoint = round((float(impostor.max()) + float(genuine.min())) / 2.0, 2)
    selected_thr = 0.40 if safe_min <= 0.40 <= safe_max else midpoint

    margin_stats = evaluate_1toN_margins(by_person)

    print("\n--- KẾT QUẢ NGƯỠNG ĐỀ XUẤT ---")
    print(f"Khoảng an toàn (FAR=0%, FRR=0%): [{safe_min:.2f}, {safe_max:.2f}]")
    print(f"Điểm trung tâm (midpoint)      : {midpoint:.2f}")
    print(f"Ngưỡng chọn chuẩn (selected)   : {selected_thr:.2f}")
    print(f"1:N Top-1 đúng: {margin_stats['top1_correct']}/{margin_stats['probes']} ({margin_stats['top1_accuracy']*100:.2f}%)")

    summary = {
        "persons": len(by_person),
        "images_ok": total_ok,
        "images_failed": len(failed),
        "failed_items": [{"image": n, "error": e} for n, e in failed],
        "genuine_pairs": int(len(genuine)),
        "impostor_pairs": int(len(impostor)),
        "recommended": {
            "safe_range": [safe_min, safe_max],
            "midpoint_threshold": midpoint,
            "selected_threshold": selected_thr,
            "min_margin_1toN": 0.05,
            "note": f"Vùng [{safe_min:.2f}, {safe_max:.2f}] đạt FAR=0%, FRR=0% trên tập đo.",
        },
        "genuine_stats": {
            "min": float(genuine.min()),
            "p5": float(np.percentile(genuine, 5)),
            "mean": float(genuine.mean()),
            "max": float(genuine.max()),
        },
        "impostor_stats": {
            "min": float(impostor.min()),
            "mean": float(impostor.mean()),
            "p95": float(np.percentile(impostor, 95)),
            "max": float(impostor.max()),
        },
        "eer": eer_row,
        "best_accuracy": best_acc_row,
        "target_far_1pct": far_1pct_row,
        "target_far_0pct": far_0_row,
        "one_to_n": margin_stats,
        "sweep": rows,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Đã lưu báo cáo tại: {out_path}")


if __name__ == "__main__":
    main()
