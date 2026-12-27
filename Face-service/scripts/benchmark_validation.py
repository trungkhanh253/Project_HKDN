"""Local CPU comparison, no persisted images or embeddings."""
from dataclasses import replace
from itertools import combinations
from pathlib import Path
from time import perf_counter
import json
import os


from app.config import Settings
from app.engine import FaceEngine
from app.engine.image import decode_image
from app.engine.align import align_face
from app.validation.quality import assess_face
from app.matching import cosine_similarity


def main() -> None:
    cfg = Settings(detector_backend="scrfd", mobilefacenet_model="disabled.tflite",
                   providers="CPUExecutionProvider")
    enhanced = replace(cfg, enable_position_check=True, enable_lighting_check=True)
    engine = FaceEngine(cfg)
    samples, vectors = [], []
    start, cpu = perf_counter(), os.times()
    for path in sorted(Path("dataset").glob("Person*/*")):
        if path.suffix.lower() not in {".jpg", ".png", ".jpeg"}:
            continue
        data = path.read_bytes()
        t0 = perf_counter()
        image = decode_image(data, cfg.max_pixels)
        t1 = perf_counter()
        faces = engine.detector.detect(image)
        t2 = perf_counter()
        row = dict(sample=path.as_posix(), count=len(faces), detection=(t2-t1)*1000)
        samples.append(row)
        if len(faces) != 1:
            row["base"] = row["extended"] = "NO_FACE" if not faces else "MULTIPLE_FACES"
            continue
        face = faces[0]
        aligned = align_face(image, face.kps, 112)
        for key, setting in [("base", cfg), ("extended", enhanced)]:
            begin = perf_counter()
            result = assess_face(image, face, setting, {}, "QUALITY_ONLY", aligned)
            row[key + "_ms"] = (perf_counter() - begin)*1000
            row[key] = result["code"]
        # Evaluate all detected pairs independently of the quality decisions.
        begin = perf_counter()
        vector = engine.recognizer.embed(aligned)
        row["embedding"] = (perf_counter()-begin)*1000
        row["total"] = (perf_counter()-t0)*1000 - row["base_ms"]
        vectors.append((path, vector))
    pairs = []
    for (a, va), (b, vb) in combinations(vectors, 2):
        begin = perf_counter()
        sim = cosine_similarity(va, vb)
        pairs.append([a.as_posix(), b.as_posix(), a.parent == b.parent, sim,
                      (perf_counter()-begin)*1000])
    duration = perf_counter()-start
    used = os.times()
    report = dict(samples=samples, pairs=pairs, threshold=cfg.match_threshold,
                  seconds=duration, cpu_seconds=used.user+used.system-cpu.user-cpu.system)
    Path("reports/validation_benchmark.json").write_text(json.dumps(report), encoding="utf8")
    print(len(samples), len(pairs), duration)


if __name__ == "__main__":
    main()
