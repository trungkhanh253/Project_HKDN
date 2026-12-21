"""Validation names and messages, independent of the inference runtime."""
PROFILES = ("QUALITY_ONLY", "ENROLLMENT", "VERIFICATION", "STRICT")
# Name, failure code, Vietnamese feedback, unit, inclusive lower and upper bounds.
LIMITS = {
    "resolution": ("LOW_RESOLUTION", "Cạnh ngắn của ảnh quá nhỏ", "px", 160, None),
    "aspect": ("INVALID_ASPECT_RATIO", "Khung ảnh quá dài", "ratio", None, 3),
    "contrast": ("LOW_CONTRAST", "Độ tương phản vùng mặt thấp", "gray std", 16, None),
    "shadow": ("UNDEREXPOSED_FACE", "Quá nhiều điểm tối trên mặt", "ratio", None, .25),
    "highlight": ("OVEREXPOSED_FACE", "Quá nhiều điểm cháy sáng trên mặt", "ratio", None, .18),
    "backlight": ("BACKLIGHT", "Nền sáng hơn mặt quá nhiều", "gray", None, 70),
    "noise": ("HIGH_NOISE", "Nhiễu cao ở vùng ít chi tiết", "gray", None, 12),
    "blocking": ("COMPRESSION_ARTIFACTS", "Chênh lệch tại biên khối 8 pixel cao", "gray", None, 10),
    "local_shadow": ("FACE_SHADOW", "Chênh sáng giữa các vùng mặt lớn", "gray", None, 95),
    "color_cast": ("COLOR_CAST", "Màu trên mặt lệch mạnh", "channel delta", None, 100),
    "focus": ("OUT_OF_FOCUS", "Gradient trên vùng mặt thấp", "Tenengrad", 120, None),
}
FLAGS = {
    "color": ("GRAYSCALE_IMAGE", "Ảnh không có màu"),
    "opaque": ("TRANSPARENT_IMAGE", "Ảnh có điểm trong suốt"),
}
INPUT = {
    "file": ("MISSING_FILE", "Thiếu tệp ảnh"),
    "upload": ("IMAGE_TOO_LARGE", "Ảnh vượt giới hạn dung lượng"),
    "decode": ("INVALID_IMAGE", "Ảnh không đọc được"),
    "pixels": ("IMAGE_TOO_LARGE", "Ảnh vượt giới hạn số điểm ảnh"),
    "frames": ("MULTI_FRAME_IMAGE", "Ảnh có nhiều khung hình"),
    "format": ("UNSUPPORTED_FORMAT", "Định dạng ảnh chưa hỗ trợ"),
    "type": ("INVALID_FILE_TYPE", "Tên hoặc MIME không khớp nội dung"),
}
FACE = {
    "detection": ("NO_FACE", "Không tìm thấy mặt"),
    "count": ("MULTIPLE_FACES", "Ảnh có nhiều khuôn mặt"),
    "bbox": ("INVALID_FACE_BBOX", "Khung mặt không hợp lệ"),
    "landmarks": ("INVALID_LANDMARKS", "Điểm mốc khuôn mặt không hợp lệ"),
    "alignment": ("ALIGNMENT_FAILED", "Không căn chỉnh được khuôn mặt"),
}
POSITION = {
    "edge": ("FACE_CROPPED", "Khuôn mặt sát hoặc vượt mép ảnh"),
    "min_area": ("FACE_TOO_FAR", "Khuôn mặt quá xa camera. Vui lòng đưa khuôn mặt lại gần hơn."),
    "max_area": ("FACE_TOO_CLOSE", "Mặt quá gần camera"),
    "offset": ("FACE_OFF_CENTER", "Khuôn mặt lệch tâm"),
    "light_delta": ("UNEVEN_LIGHTING", "Hai bên mặt sáng không đều"),
}
MESH = {
    "closed": ("EYES_CLOSED", "Hai mắt đang nhắm"),
    "wink": ("ONE_EYE_CLOSED", "Một mắt đang nhắm"),
    "squint": ("EYES_SQUINTING", "Mắt nheo quá mức"),
    "open": ("MOUTH_OPEN", "Miệng đang mở"),
    "smile": ("EXTREME_SMILE", "Nụ cười quá rộng"),
    "gaze": ("GAZE_OFF_CAMERA", "Hướng mắt có thể lệch camera"),
}
RISK = {
    **MESH,
    "mask": ("MASK_DETECTED", "Có dấu hiệu đeo khẩu trang"),
    "glasses": ("SUNGLASSES_DETECTED", "Có dấu hiệu đeo kính râm"),
    "eyes": ("EYES_OCCLUDED", "Mắt bị che"),
    "nose": ("NOSE_OCCLUDED", "Mũi bị che"),
    "mouth": ("MOUTH_OCCLUDED", "Miệng bị che"),
    "occlusion": ("FACE_OCCLUDED", "Một phần khuôn mặt có thể bị che. Vui lòng để lộ rõ cả hai mắt, mũi và miệng rồi chụp lại."),
    "expression": ("EXTREME_EXPRESSION", "Biểu cảm quá mức"),
    "makeup": ("HEAVY_MAKEUP", "Trang điểm che đặc trưng mặt"),
    "paint": ("FACE_PAINT", "Có hình vẽ trên mặt"),
    "spoof": ("SPOOF_DETECTED", "Có dấu hiệu giả mạo"),
    "composite": ("FACE_COMPOSITE_DETECTED", "Ảnh có dấu hiệu ghép khuôn mặt. Vui lòng chụp lại trực tiếp."),
    "manipulation": ("FACE_MANIPULATED", "Khuôn mặt có dấu hiệu chỉnh sửa. Vui lòng dùng ảnh chụp gốc."),
    "synthetic": ("SYNTHETIC_FACE", "Ảnh có dấu hiệu tạo bằng AI. Vui lòng chụp lại trực tiếp."),
    "liveness": ("LIVENESS_FAILED", "Không đạt kiểm tra người thật"),
    "artificial": ("ARTIFICIAL_FACE", "Có dấu hiệu khuôn mặt nhân tạo"),
    "prosthetic": ("PROSTHETIC_DETECTED", "Có dấu hiệu hóa trang"),
    "portrait": ("PORTRAIT_REVIEW", "Chưa xác định được đây là ảnh chân dung người thật. Cần xác minh thêm."),
    "fiqa": ("LOW_FACE_QUALITY", "Chất lượng khuôn mặt thấp"),
}
UNSUPPORTED = """FOREHEAD_CROPPED CHIN_CROPPED FACE_PARTIALLY_CROPPED FACE_DISTORTED
MOTION_BLUR PIXELATED_IMAGE GLASSES_GLARE FACE_GLARE ONE_EYE_OCCLUDED
PARTIAL_OCCLUSION TONGUE_OUT NON_NEUTRAL_EXPRESSION BEAUTY_FILTER EXCESSIVE_SMOOTHING
FACE_SWAP DEEPFAKE_DETECTED PRINT_ATTACK SCREEN_ATTACK REPLAY_ATTACK SCREENSHOT_DETECTED
MASK_ATTACK MASK_3D_ATTACK""".split()
OCCLUSION_MESSAGES = {
    "CLOTH_OCCLUSION": "Chăn, khăn hoặc vải có thể đang che mũi hoặc miệng. Hãy hạ vật che xuống dưới cằm.",
    "HAND_OCCLUSION": "Tay có thể đang che mặt. Hãy đưa tay ra khỏi khuôn mặt.",
    "HAIR_OCCLUSION": "Tóc có thể đang che mắt hoặc mặt. Hãy vén tóc sang hai bên.",
    "OBJECT_OCCLUSION": "Có thể có vật che trước mặt. Hãy bỏ điện thoại, cốc hoặc vật khác khỏi khung mặt.",
    "EYEWEAR_OCCLUSION": "Kính tối màu có thể đang che mắt. Hãy tháo kính để thấy rõ hai mắt.",
    "HEADWEAR_OCCLUSION": "Mũ có thể đang che mắt. Hãy chỉnh lại mũ để thấy rõ hai mắt.",
    "MASK_DETECTED": "Có dấu hiệu đeo khẩu trang. Vui lòng để lộ mũi và miệng.",
}
DETAIL = {
    **OCCLUSION_MESSAGES,
    "ANIMAL_DETECTED": "Ảnh có dấu hiệu là ảnh động vật. Vui lòng chụp một khuôn mặt người.",
    "CARTOON_DETECTED": "Ảnh có dấu hiệu là hình minh họa hoặc nhân vật đồ họa. Vui lòng chụp người thật.",
    "STATUE_DETECTED": "Ảnh có dấu hiệu là tượng hoặc mô hình điêu khắc. Vui lòng chụp người thật.",
    "PROSTHETIC_REVIEW": "Khuôn mặt có dấu hiệu đeo mặt nạ hóa trang. Cần xác minh thêm.",
    "FACE_PAINT_DETECTED": "Khuôn mặt có dấu hiệu vẽ mặt hoặc hóa trang. Vui lòng chụp lại với khuôn mặt tự nhiên.",
    "FACE_COVER_OR_PAINT": "Mặt có dấu hiệu hóa trang hoặc bị che. Hãy chụp lại để thấy rõ mắt, mũi và miệng.",
    "TOO_DARK": "Ảnh quá tối", "TOO_BRIGHT": "Ảnh quá sáng",
    "POSE_PITCH_UP": "Mặt có thể ngửa quá mức", "POSE_PITCH_DOWN": "Mặt có thể cúi quá mức",
    "FACE_NEAR_EDGE": "Mặt quá sát mép",
    "EYE_DISTANCE_TOO_SMALL": "Khoảng cách mắt quá nhỏ",
    "LIVENESS_REQUIRED": "Cần thực hiện thử thách nhiều khung hình",
    "INVALID_POSE": "Không xác định được tư thế",
    "NOT_FRONTAL": "Mặt chưa trực diện",
}
MESSAGES = {code: msg for code, msg, *_ in
            [*INPUT.values(), *FACE.values(), *POSITION.values(), *LIMITS.values(),
             *FLAGS.values(), *RISK.values()]}
MESSAGES.update(DETAIL)
MESSAGES["IMAGE_TOO_LARGE"] = "Ảnh vượt giới hạn dung lượng hoặc số điểm ảnh"
FORMATS = {"JPEG": (".jpg", ".jpeg", ".jpe"), "PNG": (".png",), "WEBP": (".webp",), "BMP": (".bmp",)}

