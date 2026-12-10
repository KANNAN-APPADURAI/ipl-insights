"""The API answers only the site's Worker (x-edge-key) and lets browsers read it only on the site."""
import pytest
from fastapi.testclient import TestClient

from app import main

SITE = "https://ipl.kannanappadurai.com"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(main, "EDGE_KEY", "s3cret-key")
    return TestClient(main.app)     # no lifespan: nothing connects to a database


def test_requests_without_the_key_are_refused(client):
    for path in ["/", "/api/meta", "/api/season/2024", "/api/leaders?category=batting", "/docs", "/openapi.json"]:
        r = client.get(path)
        assert r.status_code == 403, path
        assert r.json() == {"detail": "Forbidden"}
    assert client.get("/api/meta", headers={"x-edge-key": "wrong"}).status_code == 403


def test_the_key_lets_the_worker_through(client):
    r = client.get("/api/meta", headers={"x-edge-key": "s3cret-key"})
    assert r.status_code == 503                    # past the gate; the data is not loaded in tests
    assert client.get("/", headers={"x-edge-key": "s3cret-key"}).status_code == 200


def test_health_says_little_without_the_key(client):
    public = client.get("/api/health?deep=1").json()
    assert public == {"status": "starting"}
    full = client.get("/api/health", headers={"x-edge-key": "s3cret-key"}).json()
    assert {"status", "version", "uptime_s"} <= set(full)


def test_cors_names_only_the_site(client):
    ok = client.options("/api/meta", headers={"Origin": SITE, "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == SITE
    bad = client.options("/api/meta", headers={"Origin": "https://example.com", "Access-Control-Request-Method": "GET"})
    assert bad.status_code == 400 and "access-control-allow-origin" not in bad.headers
    r = client.get("/api/meta", headers={"Origin": "https://example.com", "x-edge-key": "s3cret-key"})
    assert "access-control-allow-origin" not in r.headers


def test_open_when_no_key_is_configured(monkeypatch):
    monkeypatch.setattr(main, "EDGE_KEY", "")
    c = TestClient(main.app)
    assert c.get("/").status_code == 200           # local development
