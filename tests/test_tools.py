import asyncio
import json
import stat

import pytest

from app import net, pipeline
from app.collectors import tools as maigret
from app.model import ent

# Form wie von generate_json_report in Maigret 0.6.7 (Feldnamen aus dem Quelltext, Inhalt erfunden)
REPORT = json.dumps({
    "Dev Forum": {"username": "alice", "url_user": "https://forum.example/u/alice", "http_status": 200,
                  "status": {"url": "https://forum.example/u/alice", "status": "Claimed", "ids": {}},
                  "ids_usernames": {"alice_work": "username", "alice": "username", "bad name!": "username"},
                  "ids_links": ["https://alice.example", "https://twitter.com/alice_t", "javascript:alert(1)"]},
    "GitHub": {"url_user": "https://github.com/alice", "status": {}},
    "Reddit": {"url_user": "https://www.reddit.com/user/alice", "status": {}},
    "Broken": {"url_user": "ftp://x"},
})

FAKE = """#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
d = a[a.index("--folderoutput") + 1]
open(os.path.join(d, "report_x_simple.json"), "w").write(%r)
open(os.path.join(d, "argv.json"), "w").write(json.dumps({"argv": a, "env": dict(os.environ)}))
""" % REPORT


@pytest.fixture
def fake_tool(tmp_path, monkeypatch):
    f = tmp_path / "maigret"
    f.write_text(FAKE)
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setitem(net.TOOLS, "maigret", (str(f), "--proxy"))


def test_parse_report():
    links = maigret.parse(REPORT, ent("username", "alice"))
    got = {(l.dst.id, l.rel) for l in links}
    assert ("account:devforum:alice", "handle_match") in got
    assert ("account:reddit:alice", "handle_match") in got  # per URL erkannt, deckt sich mit anderen Sammlern
    assert not any("github" in l.dst.id for l in links)  # eigener Sammler
    assert ("username:alice_work", "declares_alias") in got
    assert ("account:twitter:alice_t", "declares_link") in got
    assert ("url:https://alice.example", "declares_link") in got
    assert not any(l.dst.value in ("alice", "bad name!") for l in links if l.rel == "declares_alias")
    assert not any("javascript" in l.dst.value for l in links)
    assert all(l.expand is False for l in links if l.rel == "handle_match") and all(l.conf == 0.3 for l in links if l.rel == "handle_match")
    assert maigret.parse("kein json", ent("username", "alice")) == []


def test_tool_runs_only_with_proxy_and_clean_env(fake_tool, tunnel_ok, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://evil:1")
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    rc, files = asyncio.run(net.run_tool("maigret", ["--folderoutput", "{dir}", "--", "alice"]))
    info = json.loads(files["argv.json"])
    assert rc == 0 and info["argv"][:2] == ["--proxy", net.PROXY_URL] and info["argv"][-2:] == ["--", "alice"]
    assert not {"HTTPS_PROXY", "GITHUB_TOKEN"} & set(info["env"])
    assert "report_x_simple.json" in files


def test_tool_refuses_without_tunnel(fake_tool, vpn_dir):
    with pytest.raises(net.TunnelDown):
        asyncio.run(net.run_tool("maigret", ["--folderoutput", "{dir}"]))


def test_unknown_tool_is_refused(tunnel_ok):
    with pytest.raises(KeyError):
        asyncio.run(net.run_tool("rm", ["-rf", "/"]))


def test_option_like_username_is_never_passed(store):
    class C:
        async def tool(self, *a, **k):
            raise AssertionError("darf nicht laufen")
    assert asyncio.run(maigret.maigret(ent("username", "--folderoutput"), C())) == []


def test_ctx_tool_charges_budget_caches_and_stops_at_limit(fake_tool, tunnel_ok, store):
    cid = store.create_case("t", [ent("username", "alice")], 1, 500)
    ctx = pipeline.Ctx(store, cid, 500)
    args = ["--folderoutput", "{dir}", "--", "alice"]
    asyncio.run(ctx.tool("tool:k1", "maigret", args, 300))
    assert store.requests_used(cid) == 300
    asyncio.run(ctx.tool("tool:k1", "maigret", args, 300))  # aus dem Cache, kostet nichts
    assert store.requests_used(cid) == 300
    with pytest.raises(pipeline.BudgetExceeded):
        asyncio.run(ctx.tool("tool:k2", "maigret", args, 300))


def test_tool_result_is_discarded_if_tunnel_dropped(fake_tool, tunnel_ok, store, monkeypatch):
    async def bad():
        raise RuntimeError("weg")
    cid = store.create_case("t", [ent("username", "alice")], 1, 500)
    ctx = pipeline.Ctx(store, cid, 500)
    monkeypatch.setattr(net.tunnel, "_check", bad)
    with pytest.raises(net.TunnelDown):
        asyncio.run(ctx.tool("tool:k", "maigret", ["--folderoutput", "{dir}"], 10))
    assert store.requests_used(cid) == 0  # nichts gespeichert und nichts berechnet


def test_parse_real_report_shape():
    """Gekuerzt aus einem echten Maigret-0.6.7-Lauf gegen eine lokale Test-Seite (-J simple)."""
    real = json.dumps({"Local Forum": {
        "site": {"checkType": "status_code", "url": "http://forum.test/u/{username}"}, "username": "testuser",
        "url_main": "http://forum.test", "url_user": "http://forum.test/u/testuser",
        "status": {"username": "testuser", "site_name": "Local Forum", "url": "http://forum.test/u/testuser",
                   "status": "Claimed", "ids": {}, "tags": ["forum"]}, "http_status": 200, "is_similar": False}})
    (link,) = maigret.parse(real, ent("username", "testuser"))
    assert link.dst.id == "account:localforum:testuser" and link.evidence == "http://forum.test/u/testuser"
