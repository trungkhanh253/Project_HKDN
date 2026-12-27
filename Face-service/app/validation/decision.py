from ..catalog import MESSAGES, INPUT, OCCLUSION_MESSAGES
from .models import Shared, Landmarker

REJECT = {"FACE_MANIPULATED", "SYNTHETIC_FACE",
          "ARTIFICIAL_FACE", "PROSTHETIC_DETECTED"}
PRIORITY = ["ACCEPT", "REVIEW", "RETAKE", "RETRY", "REJECT"]


def gaze_advisory(name, code):
    return name == "gaze" and code in {"GAZE_OFF_CAMERA", "INCONCLUSIVE"}


def mild_signal(cfg, name, model):
    return (cfg.quality_retake_first and name in {"smile", "squint"}
            and isinstance(model, Shared) and isinstance(model.runner, Landmarker))


def action(code):
    if code in {"PORTRAIT_REVIEW", "PROSTHETIC_REVIEW"}:
        return "REVIEW"
    if code in REJECT:
        return "REJECT"
    return {"OK": "ACCEPT", "INCONCLUSIVE": "REVIEW", "MODEL_ERROR": "RETRY",
            "MODEL_UNAVAILABLE": "RETRY"}.get(code, "RETAKE")


def primary(reasons):
    return max(reasons, key=lambda c: PRIORITY.index(action(c)), default="OK")


def cover_reason(reasons, default):
    # Never hide service failures or independent evidence of manipulation.
    if any(action(c) in {"RETRY", "REJECT"} for c in reasons):
        return default
    return next((c for c in reasons if c in OCCLUSION_MESSAGES or c == "FACE_OCCLUDED"), default)


def suggestion(code):
    if code == "GAZE_OFF_CAMERA":
        return "Hãy nhìn về phía camera nếu có thể."
    if code in OCCLUSION_MESSAGES:
        return OCCLUSION_MESSAGES[code].split(". ")[-1]
    if code == "PORTRAIT_REVIEW":
        return "Chụp trực tiếp bằng camera hoặc chuyển sang xác minh thủ công."
    if action(code) != "RETAKE":
        return {"ACCEPT":"Không cần chụp lại.", "REJECT":"Chuyển sang xác minh trực tiếp.",
                "REVIEW":"Cần kiểm tra bổ sung.", "RETRY":"Thử lại khi mô hình sẵn sàng."}[action(code)]
    if code in {p[0] for p in INPUT.values()}:
        return "Gửi một ảnh JPEG hoặc PNG hợp lệ trong giới hạn kích thước."
    if code in ("FACE_TOO_SMALL", "FACE_TOO_FAR", "LOW_RESOLUTION", "EYE_DISTANCE_TOO_SMALL"):
        return "Đưa camera gần hơn hoặc tăng độ phân giải."
    if code in ("FACE_CROPPED","FACE_TOO_CLOSE","FACE_NEAR_EDGE","FACE_OFF_CENTER"):
        return "Lùi lại và đặt toàn bộ khuôn mặt ở giữa khung."
    if code in ("BLURRY", "OUT_OF_FOCUS", "HIGH_NOISE", "COMPRESSION_ARTIFACTS"):
        return "Giữ máy ổn định, lấy nét vào mắt và dùng ảnh gốc."
    if any(k in code for k in ("LIGHT","BRIGHT","EXPOSED","DARK","SHADOW","CONTRAST")):
        return "Dùng ánh sáng dịu từ phía trước và tránh nguồn sáng phía sau."
    if code in ("MASK_DETECTED","SUNGLASSES_DETECTED","FACE_COVER_OR_PAINT") or "OCCLUDED" in code:
        return "Bỏ vật che để lộ cả mắt, mũi và miệng."
    return "Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên."


def specific(check, cfg):
    name, v = check["name"], check["value"]
    if name == "eye_distance":
        return "EYE_DISTANCE_TOO_SMALL"
    if name == "min_area":
        return "FACE_TOO_FAR"
    if name == "edge" and v is not None and v > 0:
        return "FACE_NEAR_EDGE"
    if name == "brightness":
        return "TOO_DARK" if v < cfg.min_brightness else "TOO_BRIGHT"
    if name == "yaw" and v is None:
        return "INVALID_POSE"
    if name == "pitch":
        return "INVALID_POSE" if v is None else "POSE_PITCH_UP" if v < cfg.min_pitch_ratio else "POSE_PITCH_DOWN"
    return check["code"]


UNCERTAIN = {
    "occlusion": "Chưa thấy rõ khuôn mặt. Hãy để lộ cả hai mắt, mũi và miệng rồi chụp lại.",
    "composite": "Chưa loại trừ khả năng ghép mặt. Vui lòng chụp lại trực tiếp.",
    "manipulation": "Chưa xác định được ảnh có bị chỉnh sửa hay không. Vui lòng dùng ảnh gốc.",
    "synthetic": "Chưa xác định được ảnh có phải ảnh tổng hợp hay không. Cần xác minh thêm.",
    "portrait": "Chưa phân biệt được chân dung và hình mô phỏng. Hãy chụp lại với nền đơn giản.",
    "mask": "Chưa xác định được vùng mũi và miệng có bị che hay không.",
    "closed": "Chưa xác định được độ mở của hai mắt. Hãy mở mắt và nhìn thẳng.",
    "wink": "Chưa xác định được độ mở từng mắt. Hãy để lộ rõ cả hai mắt.",
    "open": "Chưa xác định được độ mở miệng. Hãy khép miệng tự nhiên.",
    "squint": "Chưa đo rõ được mí mắt.",
    "smile": "Chưa xác định được mức độ biểu cảm.",
    "gaze": "Chưa xác định được hướng nhìn. Hãy nhìn thẳng vào camera.",
}


def explain(result, cfg, messages):
    code = result["code"]
    if code == "INCONCLUSIVE":
        names = dict.fromkeys(c["name"] for c in result["checks"] if c["code"] == code)
        return " ".join(UNCERTAIN.get(n, f"Chưa đủ dữ liệu cho kiểm tra {n}.") for n in names)
    if code == "BAD_BRIGHTNESS" and cfg.quality_retake_first:
        check = next(c for c in result["checks"] if c["name"] == "brightness")
        return MESSAGES[specific(check, cfg)] + ". " + suggestion(code)
    return messages.get(code, code)


def enrich(payload, result, rows, profile, cfg, messages):
    states = {r["name"]: "SKIPPED" if r["enabled"] else "DISABLED" for r in rows}
    for name in result.get("completed", ()):
        states[name] = "PASS"
    errors = []
    for check in result["checks"]:
        name, code = check["name"], check["code"]
        states[name] = "PASS" if check["passed"] else {
            "MODEL_ERROR":"ERROR", "MODEL_UNAVAILABLE":"ERROR",
            "INCONCLUSIVE":"INCONCLUSIVE"}.get(code, "FAIL")
        if payload["metrics"] is not None and name not in ("face_min_side", "eye_distance"):
            payload["metrics"].setdefault(name, check["value"])
        if not check["passed"]:
            detail = specific(check, cfg)
            errors.append(dict(name=name, code=detail, legacy_code=code, severity="ERROR",
                               message=(UNCERTAIN.get(name, messages[detail]) if detail == "INCONCLUSIVE"
                                        else MESSAGES.get(detail, messages.get(detail, detail))),
                               suggestion=suggestion(detail)))
    errors.sort(key=lambda error: error["legacy_code"] != result["code"])
    if payload["metrics"] is not None:
        payload["metrics"].update(result.get("region_metrics", {}))
    warnings = []
    for row in result.get("warnings", ()):
        name, code = row["name"], row["code"]
        states[name] = "WARNING"
        if name == "gaze":
            payload["metrics"][name] = row["value"]
            warnings.append(row)
            continue
        if code in {"POSE_YAW_WARNING", "FACE_TOO_FAR_WARNING"}:
            warnings.append(row)
            continue
        mild = code == "INCONCLUSIVE" and name in {"smile", "squint"}
        text = {"smile":"Biểu cảm cười chưa vượt ngưỡng.",
                "squint":"Mức nheo mắt chưa vượt ngưỡng."}
        warnings.append(dict(name=name, code=code, severity="WARNING",
                             message=text[name] if mild else messages.get(code, code),
                             suggestion="Không cần chụp lại vì tín hiệu này." if mild else suggestion(code)))
        payload["metrics"][name] = row["value"]
    skipped = {k:result["code"] for k,v in states.items() if v == "SKIPPED"}
    counts = {k: list(states.values()).count(k) for k in set(states.values())}
    payload.update(passed=result["passed"], identity_verified=False, quality_score=None,
                   profile=profile, states=states, errors=errors, warnings=warnings, skipped_reasons=skipped,
                   action=action(result["code"]),
                   summary=dict(total=len(states),
                   warnings=counts.get("WARNING",0), passed=counts.get("PASS",0), failed=counts.get("FAIL",0),
                   errors=counts.get("ERROR",0), skipped=len(skipped), disabled=counts.get("DISABLED",0),
                   inconclusive=counts.get("INCONCLUSIVE",0)))

