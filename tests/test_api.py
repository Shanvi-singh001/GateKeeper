import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db import init_db

@pytest.fixture
def client(tmp_path, monkeypatch):
    from app import db
    monkeypatch.setattr(db, "DB_PATH", tmp_path/"test.db")
    import app.main as main
    monkeypatch.setattr(main, "refresh_expired", lambda: None)
    db.init_db()
    with TestClient(app) as c: yield c

def test_vendor_request_requires_vendor_role(client):
    r=client.post("/api/requests",headers={"X-Actor":"Asha"},json={"asset_id":"PLC-03","reason":"Routine maintenance","start_at":"2030-01-01T10:00:00Z","duration_minutes":60})
    assert r.status_code==403

def test_invalid_duration_rejected(client):
    r=client.post("/api/requests",headers={"X-Actor":"Karan"},json={"asset_id":"PLC-03","reason":"Routine maintenance","start_at":"2030-01-01T10:00:00Z","duration_minutes":10})
    assert r.status_code==422

def test_audit_requires_privileged_role(client):
    assert client.get("/api/audit",headers={"X-Actor":"Karan"}).status_code==403
