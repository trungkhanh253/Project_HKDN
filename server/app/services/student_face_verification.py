"""R50 verification of uploaded student photos; never trusts client vectors."""
from app.services import face_matching_service as matching
from app.services.face_service_client import (
    FaceServiceError, FaceServiceUnavailableError, FaceServiceModelMismatchError,
    get_face_service_client,
)

MODEL = "r50"


def extract_r50(image_bytes, extension=".jpg"):
    client = get_face_service_client()
    if client.mock:
        raise FaceServiceUnavailableError("Face Service thật chưa được cấu hình.")
    result = client.extract_embeddings(
        image_bytes, filename="student" + extension, model=MODEL, include_192=False,
    )
    if result.get("model") != MODEL:
        raise FaceServiceModelMismatchError("Face Service không trả về đúng R50.")
    try:
        return matching.ensure_vector_512(result.get("embedding"))
    except (ValueError, TypeError, OverflowError) as exc:
        raise FaceServiceError("Face Service trả về vector không hợp lệ.") from exc


def matches_r50(image_bytes, extension, stored):
    query = extract_r50(image_bytes, extension)
    score = matching.cosine_similarity(query, stored, model_a=MODEL, model_b=MODEL)
    return matching.is_match(score, model=MODEL)
