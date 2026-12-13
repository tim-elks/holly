import os

os.environ["HOLLY_DB_PATH"] = "/tmp/holly-test.db"

from fastapi.testclient import TestClient

from holly_api.main import app, init_db


client = TestClient(app)


def setup_function() -> None:
    if os.path.exists("/tmp/holly-test.db"):
        os.unlink("/tmp/holly-test.db")
    init_db()


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["database"] == "ok"


def test_agent_crud_and_status() -> None:
    created = client.post("/agents", json={"id": "vinted", "name": "Vinted", "status": "healthy", "detail": "Running"})
    assert created.status_code == 201

    listed = client.get("/agents")
    assert listed.status_code == 200
    assert listed.json()[0]["id"] == "vinted"

    summary = client.get("/status")
    assert summary.json()["counts"]["healthy"] == 1

    updated = client.patch("/agents/vinted", json={"status": "degraded", "detail": "Rate limited"})
    assert updated.status_code == 200
    assert updated.json()["status"] == "degraded"

    deleted = client.delete("/agents/vinted")
    assert deleted.status_code == 204


def test_invalid_agent() -> None:
    response = client.post("/agents", json={"id": "bad id", "name": "Bad"})
    assert response.status_code == 422
