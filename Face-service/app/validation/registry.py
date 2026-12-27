from ..catalog import (FACE, FLAGS, INPUT, LIMITS, POSITION, PROFILES, RISK, UNSUPPORTED,
                       MESSAGES, FORMATS, OCCLUSION_MESSAGES)
from .decision import action, suggestion, mild_signal


def core_checks(c):
    checks = [
        {"name": "face_min_side", "metric": "face_size",  "code": "FACE_TOO_SMALL",
         "rule": f">= {c.min_face_px} px",             "min": c.min_face_px,
         "description": "Cạnh nhỏ nhất của bbox khuôn mặt (pixel)"},
        {"name": "eye_distance",  "metric": "eye_dist",   "code": "FACE_TOO_SMALL",
         "rule": f">= {c.min_eye_dist_px} px",         "min": c.min_eye_dist_px,
         "description": "Khoảng cách Euclid giữa tâm 2 mắt (pixel)"},
        {"name": "det_score",     "metric": "det_score",  "code": "LOW_DET_SCORE",
         "rule": f">= {c.min_det_score}",              "min": c.min_det_score,
         "description": "Độ tin cậy detector khuôn mặt (0–1)"},
        {"name": "roll",          "metric": "roll",       "code": "POSE_ROLL",
         "rule": f"|roll| <= {c.max_roll_deg}°",        "max": c.max_roll_deg,
         "description": "Góc nghiêng đầu trái/phải (độ), ước tính từ đường nối 2 mắt"},
        {"name": "yaw",           "metric": "yaw",        "code": "POSE_YAW",
         "rule": f"|yaw| <= {c.max_yaw_deg}°",          "max": c.max_yaw_deg,
         "description": "Góc quay mặt sang ngang (độ), ước tính từ vị trí mũi so với 2 mắt"},
        {"name": "pitch",         "metric": "pitch",      "code": "POSE_PITCH",
         "rule": f"{c.min_pitch_ratio} <= pitch <= {c.max_pitch_ratio}",
         "min": c.min_pitch_ratio, "max": c.max_pitch_ratio,
         "description": ("Tỉ lệ vị trí mũi so với miệng (sau khi bù roll). "
                         "Nhìn thẳng: mũi nằm giữa đường nối hai mắt và miệng.")},
        {"name": "blur",          "metric": "blur",       "code": "BLURRY",
         "rule": f">= {c.min_blur_var:g} (Laplacian var)", "min": c.min_blur_var,
         "description": "Phương sai Laplacian trên ảnh aligned 112×112 — đo độ sắc nét"},
        {"name": "brightness",    "metric": "brightness", "code": "BAD_BRIGHTNESS",
         "rule": f"{c.min_brightness:g} <= brightness <= {c.max_brightness:g}",
         "min": c.min_brightness, "max": c.max_brightness,
         "description": "Cường độ sáng trung bình (grayscale 0–255) trên ảnh aligned 112×112"},
    ]

    if c.min_detail_ratio:
        blur = next(row for row in checks if row["name"] == "blur")
        blur["rule"] += f" và detail_ratio >= {c.min_detail_ratio:g}"
        blur["min_detail_ratio"] = c.min_detail_ratio
        blur["description"] += ". Kiểm tra thêm chi tiết vùng mắt và giữa mặt."
    return checks


def registry(cfg, models, profile):
    rows = []

    def add(name, pair, category, enabled=True, lo=None, hi=None, unit=None, rule=None, metric=None):
        code, description = pair[:2]
        ai = category == "AI"
        warning = name in cfg.warning_checks
        loaded = name in models if ai else None
        if ai:
            rule = "required"
            if loaded:
                model = models[name]
                rule = f"< {model.low}, reject >= {model.high}" if name != "portrait" else f"< {model.low}, review >= {model.high}"
        if name == "alignment":
            rule = "112x112"
        if rule is None:
            rule = f">= {lo}" if lo is not None else f"<= {hi}" if hi is not None else "PASS"
        rows.append(dict(name=name, status=("MODEL_UNAVAILABLE" if enabled and ai and not loaded
                                           else "ENABLED" if enabled else "DISABLED"), category=category, description=description, code=code,
                         enabled=enabled, required=enabled and not warning, supported=not ai or loaded,
                         model_required=ai, model_loaded=loaded, min=lo, max=hi, unit=unit,
                         metric=metric or name, rule=rule, severity="WARNING" if warning else "ERROR",
                         action="ACCEPT" if warning else action(code),
                         message=MESSAGES.get(code, description), suggestion=suggestion(code),
                         profiles=[p for p in PROFILES if (name in cfg.risks(p) if ai else enabled)]))

    for name, pair in INPUT.items():
        options = {"upload": dict(hi=cfg.max_upload_mb, unit="MiB"),
                   "pixels": dict(hi=cfg.max_pixels, unit="px"),
                   "format": dict(rule=", ".join(FORMATS)),
                   "frames": dict(rule="= 1")}
        add(name, pair, "INPUT", **options.get(name, {}))
    for name, pair in FLAGS.items():
        add(name, pair, "INPUT", name in cfg.extra_checks)
    for name, pair in FACE.items():
        add(name, pair, "FACE")
    for item in core_checks(cfg):
        name = item["name"]
        unit = {"face_min_side":"px", "eye_distance":"px", "roll":"deg", "yaw":"deg (ước tính)",
                "pitch":"ratio", "brightness":"gray", "blur":"Laplacian variance"}.get(name, "score")
        lo = -item["max"] if name in ("roll","yaw") else item.get("min")
        add(name, (item["code"], item["description"]), "BASE", True, lo, item.get("max"),
            unit, item["rule"], item["metric"])
    for name, pair in POSITION.items():
        light = name == "light_delta"
        lo = {"edge":cfg.min_edge_margin, "min_area":cfg.min_face_area_ratio}.get(name)
        hi = {"max_area":cfg.max_face_area_ratio, "offset":cfg.max_face_center_offset,
              "light_delta":cfg.max_lighting_difference}.get(name)
        add(name, pair, "LIGHT" if light else "POSITION",
            cfg.enable_lighting_check if light else cfg.enable_position_check,
            lo, hi, "gray" if light else "ratio")
    for name, pair in LIMITS.items():
        add(name, pair, "QUALITY", name in cfg.extra_checks, *cfg.bounds(name), pair[2])
    for name, pair in RISK.items():
        add(name, pair, "AI", name in cfg.risks(profile), unit="score")
    for row in rows:
        if row["name"] == "occlusion" and cfg.screen_occlusion:
            row["additional_codes"] = list(OCCLUSION_MESSAGES)
        if row["name"] == "mask" and cfg.quality_retake_first:
            row["additional_codes"] = ["FACE_COVER_OR_PAINT"]
        if row["name"] == "blur":
            row["min_detail_ratio"] = cfg.min_detail_ratio
        if row["category"] == "AI" and row["model_loaded"]:
            model = models[row["name"]]
            if row["name"] == "gaze":
                row.update(rule=f"warning >= {model.low}", severity="WARNING", action="ACCEPT",
                           uncertain_action="WARNING", additional_codes=["GAZE_UNCERTAIN"])
            elif mild_signal(cfg, row["name"], model):
                row["uncertain_action"] = "WARNING"
            else:
                row["uncertain_action"] = "REVIEW"
    return rows

