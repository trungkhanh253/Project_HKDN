"""Route contract only. No running API, Redis, PostgreSQL or face service required."""
import re

import pytest

from app import create_app


COURSE = "/subjects/{subject_id}"
LESSON = COURSE + "/sessions/{session_id}"
EXCEPTION = COURSE + "/exceptions/{request_id}"
REMOVED = {
    "/sync/revision-capabilities": "GET",
    COURSE + "/students/{student_id}/revision": "GET PUT",
    LESSON + "/local-imports": "POST",
    "/student/me/exceptions": "GET POST",
    COURSE + "/exceptions": "GET",
    EXCEPTION + "/evidence": "GET",
    EXCEPTION + "/decision": "POST",
    COURSE + "/sessions": "GET POST",
    LESSON + "/state": "POST",
    LESSON + "/roster": "GET",
    LESSON + "/results": "GET",
    "/student/me/sessions": "GET",
    COURSE + "/context-policy": "GET PUT",
    LESSON + "/context-policy": "GET PUT",
}
RETAINED = {
    "/auth/me/onboarding": "GET PUT",
    "/student/me/onboarding": "GET PUT",
    COURSE + "/students/{student_id}/join-date": "GET PUT",
    LESSON + "/results/{student_id}": "PUT",
    LESSON + "/spot-checks": "GET POST",
    LESSON + "/spot-checks/{student_id}": "PUT",
    "/sync/pull": "GET POST",
    "/sync/push": "POST",
    "/dashboard/session-summary": "GET",
    COURSE + "/attendance-calendar": "GET POST",
    "/attendance/qr/sessions": "POST",
    "/student/me/qr-scan": "POST",
    "/student/me/qr-checkin": "POST",
    "/attendance/face/identify": "POST",
    "/student/me/history": "GET",
    "/student/me/attendance-summary": "GET",
    "/audit-events": "GET",
}


@pytest.fixture(scope="module")
def api():
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE_URL", "sqlite:///:memory:")
        patch.setenv("ENFORCE_HTTPS", "false")
        patch.setenv("SECRET_KEY", "test-only-week8-route-contract")
        app = create_app()
        app.testing = True
        client = app.test_client()
        spec = client.get("/api/v1/openapi.json")
        assert spec.status_code == 200
        yield client, spec.get_json()["paths"]


def concrete(path):
    return "/api/v1" + re.sub(r"\{[^}]+\}", "sample", path)


@pytest.mark.parametrize("method,path", [
    (method, path) for path, verbs in REMOVED.items() for method in verbs.split()
])
def test_retired_endpoint_is_not_published(api, method, path):
    client, paths = api
    assert path not in paths
    assert client.open(concrete(path), method=method).status_code == 404


def test_related_endpoints_are_still_available(api):
    client, paths = api
    router = client.application.url_map.bind("localhost")
    for path, verbs in RETAINED.items():
        for method in verbs.split():
            assert method.lower() in paths[path], (method, path)
            router.match(concrete(path), method=method)
