import pytest
from fastapi.testclient import TestClient

from app import main, net
from tests.conftest import GOOD_CONF, KEY


@pytest.fixture
def client(tmp_path, vpn_dir, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "api.db"))
    monkeypatch.setattr(main, "REGISTRY", {})
    net.tunnel.reset("aus")
    with TestClient(main.app, base_url="http://localhost:8000") as c:
        yield c


def test_host_and_origin_are_checked(client):
    assert client.get("/api/vpn").status_code == 200
    assert client.get("/api/vpn", headers={"host": "evil.example"}).status_code == 403  # DNS-Rebinding
    r = client.put("/api/vpn", content=GOOD_CONF, headers={"origin": "https://evil.example"})
    assert r.status_code == 403 and not net.conf_path().exists()  # fremde Webseite darf keine VPN-Datei setzen
    assert client.put("/api/vpn", content=GOOD_CONF, headers={"origin": "http://localhost:8000"}).status_code == 200


def test_security_headers(client):
    h = client.get("/").headers
    assert "default-src 'none'" in h["content-security-policy"] and "img-src 'self' data:" in h["content-security-policy"]
    assert h["referrer-policy"] == "no-referrer"


def test_upload_validates_and_never_returns_the_key(client):
    assert client.put("/api/vpn", content="[Interface]\nPostUp = id\n").status_code == 422
    assert client.put("/api/vpn", content=GOOD_CONF).json() == {"saved": True, "endpoint": "193.32.127.66:51820"}
    status = client.get("/api/vpn")
    assert status.json()["has_conf"] is True and KEY not in status.text
    assert client.delete("/api/vpn").json() == {"deleted": True} and not net.conf_path().exists()


def test_no_case_without_tunnel(client):
    r = client.post("/api/cases", json={"seeds": [{"type": "username", "value": "alice"}]})
    assert r.status_code == 409 and "Tunnel" in r.json()["detail"]


def test_case_lifecycle(client, tunnel_ok):
    bad = client.post("/api/cases", json={"seeds": [{"type": "email", "value": "kaputt"}]})
    assert bad.status_code == 422
    assert client.post("/api/cases", json={"seeds": [{"type": "phone", "value": "1"}]}).status_code == 422
    cid = client.post("/api/cases", json={"seeds": [{"type": "username", "value": "Alice"}], "max_depth": 2}).json()["id"]
    g = client.get(f"/api/cases/{cid}/graph").json()
    assert [n["id"] for n in g["nodes"]] == ["username:alice"]
    assert client.get(f"/api/cases/{cid}/export").json()["case"]["id"] == cid
    assert client.get(f"/api/cases/{cid}/clusters").json() == {}
    assert client.delete(f"/api/cases/{cid}").json() == {"deleted": True}
    assert client.get(f"/api/cases/{cid}").status_code == 404


def test_oversized_upload_is_rejected_before_it_is_read_fully(client):
    r = client.put("/api/vpn", content="x" * 20_000)
    assert r.status_code == 413 and not net.conf_path().exists()


def test_seed_values_that_could_alter_urls_are_rejected(client, tunnel_ok):
    for seed in [{"type": "username", "value": "a/../b"}, {"type": "username", "value": "a?x"}, {"type": "domain", "value": "evil.com/x"}]:
        assert client.post("/api/cases", json={"seeds": [seed]}).status_code == 422


def test_domain_access_needs_password(client, monkeypatch):
    import base64
    monkeypatch.setenv("ALLOWED_HOSTS", "osint.example.org")
    h = {"host": "osint.example.org"}
    assert client.get("/api/vpn", headers=h).status_code == 403  # Domain erlaubt, aber kein BASIC_AUTH gesetzt
    monkeypatch.setenv("BASIC_AUTH", "me:secret")
    assert client.get("/api/vpn", headers=h).status_code == 401
    bad = {**h, "authorization": "Basic " + base64.b64encode(b"me:wrong").decode()}
    assert client.get("/api/vpn", headers=bad).status_code == 401
    good = {**h, "authorization": "Basic " + base64.b64encode(b"me:secret").decode()}
    assert client.get("/api/vpn", headers=good).status_code == 200
    assert client.get("/api/vpn", headers={**good, "host": "evil.example"}).status_code == 403
    assert client.put("/api/vpn", content="x", headers={**good, "origin": "https://evil.example"}).status_code == 403


def test_allowed_hosts_tolerates_scheme_and_port(client, monkeypatch):
    import base64
    monkeypatch.setenv("ALLOWED_HOSTS", " https://Osint.Example.org:8000/ , 203.0.113.7")
    monkeypatch.setenv("BASIC_AUTH", "me:secret")
    auth = {"authorization": "Basic " + base64.b64encode(b"me:secret").decode()}
    for host in ("osint.example.org", "osint.example.org:443", "203.0.113.7:8000"):
        assert client.get("/api/vpn", headers={**auth, "host": host}).status_code == 200, host
