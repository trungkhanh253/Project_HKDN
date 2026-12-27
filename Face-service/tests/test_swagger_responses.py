from fastapi.testclient import TestClient

from app.config import Settings
from app.db import FaceStore
from app.main import create_app


def test_swagger_documents_validation_responses(engine_factory):
    app = create_app(Settings(api_key="test"), engine_factory(lambda _: []), FaceStore(":memory:"))
    with TestClient(app) as client:
        assert "/docs/openapi.json" in client.get("/docs").text
        docs = client.get("/docs/openapi.json").json()["paths"]
        full = client.get("/openapi.json").json()["paths"]
        validate = "/api/v1/faces/validate"
        config = "/api/v1/faces/quality-config"
        responses = docs[validate]["post"]["responses"]
        assert responses == full[validate]["post"]["responses"]
        assert {"200", "400", "401", "413", "415", "422", "503"} <= responses.keys()
        assert "example" not in responses["200"]["content"]["application/json"]
        examples = responses["422"]["content"]["application/json"]["examples"]
        assert {"MULTIPLE_FACES", "BAD_BRIGHTNESS"} <= examples.keys()
        assert set(docs[config]["get"]["responses"]) == {"200"}
        assert client.get(config).status_code == 401
        headers = {"X-API-Key": "test"}
        assert client.post(validate, headers=headers).status_code == 422
        r = client.post(validate, headers=headers, files={"file": ("bad.jpg", b"bad", "image/jpeg")})
        assert r.status_code == 400 and r.json()["code"] == "INVALID_IMAGE"
