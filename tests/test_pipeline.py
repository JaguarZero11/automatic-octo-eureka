import asyncio

import pytest

from app import net, pipeline
from app.model import Link, ent


def seeded(store, depth=2, budget=100, seeds=("a",)):
    return store.create_case("t", [ent("username", s) for s in seeds], depth, budget)


def chain(store):
    """Fake-Sammler: username a -> account x (Tiefe 1) -> url u (Tiefe 2) -> email m (Tiefe 3)."""
    async def step(e, ctx):
        nxt = {"username:a": ("account", "p:x"), "account:p:x": ("url", "https://u.example"), "url:https://u.example": ("email", "m@u.example")}
        t = nxt.get(e.id)
        return [Link(e, ent(*t), "rel", 0.9, "fake")] if t else []
    return {"username": [step], "account": [step], "url": [step], "email": [step]}


def test_depth_limit_stores_leaf_but_does_not_expand(store):
    cid = seeded(store, depth=2)
    asyncio.run(pipeline.run_case(store, cid, chain(store)))
    ids = {n["id"] for n in store.graph(cid)[0]}
    assert ids == {"username:a", "account:p:x", "url:https://u.example", "email:m@u.example"}
    assert store.get_case(cid)["status"] == "done"
    mail = next(n for n in store.graph(cid)[0] if n["type"] == "email")
    assert mail["depth"] == 3 and mail["state"] == "new"  # gespeichert, aber jenseits der Tiefe nicht abgefragt
    assert store.counts(cid)["open"] == 0  # "offen" zaehlt nur, was ein Fortsetzen noch abfragen wuerde


def test_expand_false_is_stored_not_queried(store):
    seen = []

    async def c(e, ctx):
        seen.append(e.id)
        return [Link(e, ent("key", "SHA256:abc"), "has_key", 0.9, "fake", expand=False)] if e.type == "username" else []
    cid = seeded(store)
    asyncio.run(pipeline.run_case(store, cid, {"username": [c], "key": [c]}))
    assert seen == ["username:a"] and len(store.graph(cid)[0]) == 2


def test_same_entity_from_two_sources_is_one_node(store):
    async def c(e, ctx):
        return [Link(e, ent("email", "X@Y.org"), "r", 0.5, "s1"), Link(e, ent("email", "x@y.org"), "r", 0.7, "s2")]
    cid = seeded(store)
    asyncio.run(pipeline.run_case(store, cid, {"username": [c]}))
    nodes, edges = store.graph(cid)
    assert len(nodes) == 2 and len(edges) == 2


def test_broken_collector_is_logged_and_does_not_stop_the_run(store):
    async def bad(e, ctx):
        raise RuntimeError("kaputt")

    async def good(e, ctx):
        return [Link(e, ent("email", "m@x.org"), "r", 0.5, "g")]
    cid = seeded(store)
    asyncio.run(pipeline.run_case(store, cid, {"username": [bad, good]}))
    assert store.counts(cid)["errors"] == 1 and store.counts(cid)["nodes"] == 2


def test_tunnel_loss_pauses_and_resume_finishes(store):
    state = {"down": True}

    async def c(e, ctx):
        if state["down"]:
            raise net.TunnelDown("weg")
        return [Link(e, ent("email", "m@x.org"), "r", 0.5, "g")]
    cid = seeded(store)
    assert asyncio.run(pipeline.run_case(store, cid, {"username": [c]}))[0] == "paused"
    assert store.get_case(cid)["status"] == "paused" and store.counts(cid)["nodes"] == 1
    state["down"] = False
    asyncio.run(pipeline.run_case(store, cid, {"username": [c]}))
    assert store.get_case(cid)["status"] == "done" and store.counts(cid)["nodes"] == 2


def test_budget_stops_the_run(store, monkeypatch):
    async def fake_fetch(url, headers=None, max_bytes=0):
        return 200, b"{}", url, {}
    monkeypatch.setattr(net, "fetch", fake_fetch)

    async def c(e, ctx):
        await ctx.get("https://a.example/1")
        await ctx.get("https://a.example/2")
        return []
    cid = seeded(store, budget=1)
    assert asyncio.run(pipeline.run_case(store, cid, {"username": [c]}))[0] == "budget"
    assert store.get_case(cid)["status"] == "budget"


def test_ctx_get_caches_per_case_and_rejects_non_http(store, monkeypatch):
    calls = []

    async def fake_fetch(url, headers=None, max_bytes=0):
        calls.append(url)
        return 200, b'{"a": 1}', url, {}
    monkeypatch.setattr(net, "fetch", fake_fetch)
    cid = seeded(store)
    ctx = pipeline.Ctx(store, cid, 10)

    async def go():
        r1 = await ctx.get("https://x.example/a")
        r2 = await ctx.get("https://x.example/a")
        return r1, r2
    r1, r2 = asyncio.run(go())
    assert calls == ["https://x.example/a"] and r2.json() == {"a": 1}

    async def real():
        return await ctx.get("file:///etc/passwd")
    monkeypatch.undo()
    monkeypatch.setattr(net.tunnel, "ok", True)
    monkeypatch.setattr(net.tunnel, "checked", __import__("time").monotonic())
    with pytest.raises((pipeline.FetchError, net.TunnelDown)):
        asyncio.run(real())


def test_transport_error_with_tunnel_down_becomes_tunneldown(store, monkeypatch):
    async def fail(url, headers=None, max_bytes=0):
        raise net.TransportError("proxy weg")

    async def not_ok():
        return False
    monkeypatch.setattr(net, "fetch", fail)
    monkeypatch.setattr(net.tunnel, "refresh", not_ok)
    monkeypatch.setattr(net.tunnel, "error", "Tunnel weg")
    ctx = pipeline.Ctx(store, seeded(store), 10)
    with pytest.raises(net.TunnelDown):
        asyncio.run(ctx.get("https://x.example/"))


def test_failed_requests_count_to_the_budget_and_are_retried_on_resume(store, monkeypatch):
    calls = []

    async def flaky(url, headers=None, max_bytes=0):
        calls.append(url)
        if len(calls) == 1:
            raise net.TransportError("kaputt")
        return 200, b"ok", url, {}

    async def tunnel_ok():
        return True
    monkeypatch.setattr(net, "fetch", flaky)
    monkeypatch.setattr(net.tunnel, "refresh", tunnel_ok)
    cid = seeded(store)
    ctx = pipeline.Ctx(store, cid, 10)

    async def go():
        with pytest.raises(pipeline.FetchError):
            await ctx.get("https://x.example/a")
        assert store.requests_used(cid) == 1  # der Fehlversuch zaehlt
        assert store.evidence_get(cid, "https://x.example/a") is None  # ... wird aber nicht als Antwort gecacht
        return await ctx.get("https://x.example/a")
    assert asyncio.run(go()).text == "ok" and len(calls) == 2 and store.requests_used(cid) == 1


def test_timeout_is_a_fetch_error_not_a_crash(store, monkeypatch):
    async def slow(url, headers=None, max_bytes=0):
        raise TimeoutError

    async def tunnel_ok():
        return True
    monkeypatch.setattr(net, "fetch", slow)
    monkeypatch.setattr(net.tunnel, "refresh", tunnel_ok)
    ctx = pipeline.Ctx(store, seeded(store), 10)
    with pytest.raises(pipeline.FetchError):
        asyncio.run(ctx.get("https://x.example/"))
