"""Sprint 24G browser MVP smoke tests."""

from fastapi.testclient import TestClient
from app.main import app


def test_browser_resources():
    with TestClient(app) as client:
        for path in (
            "/workspace-ui",
            "/workspace-ui/style.css",
            "/workspace-ui/app.js",
            "/workspace-ui/assessments.js",
        ):
            response = client.get(path)
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"


def test_browser_does_not_bypass_auth():
    from app.security import require_identity

    previous = dict(app.dependency_overrides)

    try:
        app.dependency_overrides.pop(require_identity, None)

        with TestClient(app) as client:
            assert client.get("/v1/auth/me").status_code == 401
            assert client.get("/v1/workspace/cases").status_code == 401
            assert client.post(
                "/v1/workspace/cases/example/assessments"
            ).status_code == 401
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_browser_source_safeguards():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    html = (root / "app/browser_ui/index.html").read_text()
    scripts = "".join(
        (root / "app/browser_ui" / name).read_text()
        for name in ("app.js", "assessments.js")
    )

    assert 'id="case-form"' in html
    assert 'id="run-assessment"' in html
    assert "Create review draft" in scripts
    assert "localStorage" not in scripts
    assert "sessionStorage" not in scripts
    assert "innerHTML" not in scripts
