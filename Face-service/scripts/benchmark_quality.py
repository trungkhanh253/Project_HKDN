"""CPU quality benchmark. No images or embeddings written. Use --models for optional weights."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import json
import time
import numpy as np
import psutil
from app.config import Settings
from app.engine.scrfd import ScrfdDetector
from app.validation.policy import load_classifiers
from app.validation.quality import validate_face_quality
from app.catalog import LIMITS, MESH


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cfg = Settings(mesh_path=str(args.models/"landmarker.task"), pad_path=str(args.models/"mn3.onnx"),
                   mask_dir=str(args.models), required_checks=(*MESH, "spoof", "mask"),
                   extra_checks=tuple(LIMITS),
                   enable_position_check=True, enable_lighting_check=True)
    models = load_classifiers(cfg)
    if set(cfg.required_checks) - models.keys():
        raise RuntimeError("Missing model(s): " + str(set(cfg.required_checks)-models.keys()))
    times = defaultdict(list)
    class Timer:
        def __init__(self, target, key):
            self.target, self.key = target, key

        def __call__(self, *args):
            start = time.perf_counter()
            result = self.target(*args)
            times[self.key].append(1000*(time.perf_counter()-start))
            return result

    shared = {}
    for name, model in models.items():
        runner = model.runner
        model.runner = shared.setdefault(runner, Timer(runner, type(runner).__name__))
    class Detector:
        detect = Timer(ScrfdDetector(str(Path(cfg.models_dir)/cfg.scrfd_model),
                                    ["CPUExecutionProvider"]).detect, "SCRFD")
    validate = Timer(validate_face_quality, "overall")
    counts, failures = Counter(), Counter()
    states = defaultdict(Counter)
    process = psutil.Process()
    cpu = time.process_time()
    start = time.perf_counter()
    peak = 0
    for path in sorted(Path("dataset").glob("Person*/*")):
        if path.suffix.lower() not in (".jpg", ".jpeg", ".png"):
            continue
        result = validate(path.read_bytes(), Detector(), cfg, models)
        counts[result["code"]] += 1
        for row in result["checks"]:
            states[row["name"]]["PASS" if row["passed"] else row["code"]] += 1
        failures.update(result["reasons"])
        peak = max(peak, process.memory_info().rss)
    elapsed = time.perf_counter()-start
    stats = {k: dict(n=len(v), mean=float(np.mean(v)), p50=float(np.percentile(v,50)),
                     p95=float(np.percentile(v,95)), p99=float(np.percentile(v,99))) for k,v in times.items()}
    out = dict(ms=stats, states=states, decisions=counts, failures=failures, rss_sample_max_mb=peak/2**20,
               cpu_core_percent=100*(time.process_time()-cpu)/elapsed, seconds=elapsed)
    args.output.write_text(json.dumps(out, indent=2),encoding="utf8")
    print(json.dumps(out))


if __name__ == "__main__":
    main()

