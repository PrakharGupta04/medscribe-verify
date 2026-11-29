from backend.app.core.config import settings


def test_health_check(client, monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "x")
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "Medscribe-Verify" in data["service"]
    assert data["version"] == "1.0.0"


def test_health_check_degraded_when_no_groq_key(client, monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "degraded"
    assert "Medscribe-Verify" in data["service"]
    assert data["version"] == "1.0.0"
