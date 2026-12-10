"""The API answers only the site's Worker (Ed25519-signed requests) and lets browsers read it only on the site."""
import base64
import time

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from app import main

SITE = "https://ipl.kannanappadurai.com"
KEY = Ed25519PrivateKey.generate()


def signed(target, ts=None, key=KEY, method="GET"):
    ts = int(time.time()) if ts is None else ts
    sig = key.sign(f"{ts}\n{method}\n{target}".encode())
    return {"x-edge-ts": str(ts), "x-edge-sig": base64.urlsafe_b64encode(sig).rstrip(b"=").decode()}


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(main, "VERIFIER", KEY.public_key())
    return TestClient(main.app)     # no lifespan: nothing connects to a database


def test_unsigned_requests_are_refused(client):
    for path in ["/", "/api/meta", "/api/season/2024", "/api/leaders?category=batting", "/docs", "/openapi.json"]:
        r = client.get(path)
        assert r.status_code == 403, path
        assert r.json() == {"detail": "Forbidden"}


def test_a_valid_signature_gets_through(client):
    assert client.get("/api/meta", headers=signed("/api/meta")).status_code == 503   # past the gate; no data in tests
    q = "/api/leaders?category=batting&season=2024&v=abc"
    assert client.get(q, headers=signed(q)).status_code != 403
    assert client.get("/", headers=signed("/")).status_code == 200


def test_bad_signatures_are_refused(client):
    assert client.get("/api/meta", headers=signed("/api/season/2024")).status_code == 403          # other URL
    assert client.get("/api/meta?x=1", headers=signed("/api/meta")).status_code == 403            # query changed
    assert client.get("/api/meta", headers=signed("/api/meta", ts=int(time.time()) - 600)).status_code == 403  # stale
    other = Ed25519PrivateKey.generate()
    assert client.get("/api/meta", headers=signed("/api/meta", key=other)).status_code == 403      # wrong key
    assert client.get("/api/meta", headers={"x-edge-ts": "x", "x-edge-sig": "!!"}).status_code == 403


def test_health_says_little_without_a_signature(client):
    assert client.get("/api/health?deep=1").json() == {"status": "starting"}
    full = client.get("/api/health", headers=signed("/api/health")).json()
    assert {"status", "version", "uptime_s"} <= set(full)


def test_cors_names_only_the_site(client):
    ok = client.options("/api/meta", headers={"Origin": SITE, "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == SITE
    bad = client.options("/api/meta", headers={"Origin": "https://example.com", "Access-Control-Request-Method": "GET"})
    assert bad.status_code == 400 and "access-control-allow-origin" not in bad.headers
    r = client.get("/api/meta", headers={"Origin": "https://example.com", **signed("/api/meta")})
    assert "access-control-allow-origin" not in r.headers


def test_open_when_no_key_is_configured(monkeypatch):
    monkeypatch.setattr(main, "VERIFIER", None)
    assert TestClient(main.app).get("/").status_code == 200     # local development
