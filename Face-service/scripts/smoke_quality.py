"""Exercise both API routes locally with real CPU models, without writing a face record."""
from pathlib import Path
from types import SimpleNamespace
from fastapi.testclient import TestClient
from app.config import Settings
from app.db import FaceStore
from app.engine.scrfd import ScrfdDetector
from app.main import create_app
from app.catalog import MESH


def main():
    config = Settings(mesh_path="models/quality/landmarker.task", pad_path="models/quality/mn3.onnx",
                      mask_dir="models/quality", portrait_dir="models/quality", allow_debug=False,
                      profile_checks={"STRICT":["portrait",*MESH,"spoof","mask"]})
    detector = ScrfdDetector("models/det_10g.onnx", ["CPUExecutionProvider"])
    app = create_app(config, SimpleNamespace(detector=detector), FaceStore(":memory:"))
    headers = {"X-API-Key":config.api_key}
    with TestClient(app, headers=headers) as client:
        root = "/api/v1/faces/"
        config_json = client.get(root+"quality-config").json()
        print("Loaded:", config_json["validation"]["loaded"])
        assert config_json["ready"]
        data = Path("dataset/Person1/AnhChinhDien.jpg").read_bytes()
        for profile in (None, "QUALITY_ONLY"):
            response = client.post(root+"validate",files={"file":("test.jpg",data,"image/jpeg")},
                                   data={"detailed":"true","debug":"true", **({"profile":profile} if profile else {})})
            body = response.json()
            print(profile, response.status_code, body["code"], body["summary"])
            assert "face" not in body and not body["identity_verified"]
            assert response.status_code in (200,422) and not body["summary"]["errors"]
            assert body["profile"] == "STRICT"
            assert all(body["states"][name] in ("PASS","FAIL","INCONCLUSIVE")
                           for name in config.profile_checks["STRICT"])


if __name__ == "__main__":
    main()

