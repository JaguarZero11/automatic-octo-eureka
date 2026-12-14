"""Breitensuche ueber Entities. Zustand steht in der Datenbank, deshalb ist jeder Lauf fortsetzbar."""
import asyncio
import json
from dataclasses import dataclass
from urllib.parse import urlsplit

from . import net
from .store import Store

RETRY = {429, 500, 502, 503, 504}


class BudgetExceeded(Exception):
    pass


class FetchError(Exception):
    pass


@dataclass
class Resp:
    status: int
    text: str
    url: str

    def json(self):
        return json.loads(self.text)


class Ctx:
    """Alles, was ein Sammler braucht: Abfragen mit Cache, Budget und Rate-Limit pro Host."""

    def __init__(self, store: Store, case_id: str, budget: int, parallel: int = 12, per_host: int = 2):
        self.store, self.case_id, self.budget = store, case_id, budget
        self._global = asyncio.Semaphore(parallel)
        self._hosts: dict[str, asyncio.Semaphore] = {}
        self._per_host = per_host
        self._tool = asyncio.Semaphore(1)  # ein Werkzeug gleichzeitig: sie machen selbst viele Anfragen

    def _host(self, h):
        return self._hosts.setdefault(h, asyncio.Semaphore(self._per_host))

    async def get(self, url: str, headers: dict | None = None, keep: int = 200_000) -> Resp:
        hit = self.store.evidence_get(self.case_id, url)
        if hit:
            return Resp(*hit)
        if self.store.requests_used(self.case_id) >= self.budget:
            raise BudgetExceeded
        host = urlsplit(url).hostname or ""
        async with self._global, self._host(host):
            for attempt in range(3):
                try:
                    status, body, final, hdrs = await net.fetch(url, headers, max_bytes=min(max(500_000, keep), 5_000_000))
                except net.TunnelDown:
                    raise
                except (net.TransportError, ValueError, TimeoutError) as e:
                    # Schiedsrichter ist der Tunnel-Check: steht er nicht mehr, ist es kein Fehler der Zielseite.
                    if not await net.tunnel.refresh():
                        raise net.TunnelDown(net.tunnel.error) from None
                    self.store.evidence_put(self.case_id, url, 0, "", url)  # zaehlt zum Budget, wird beim Fortsetzen wiederholt
                    raise FetchError(f"{type(e).__name__} bei {host}") from None
                if status in RETRY and attempt < 2:
                    try:
                        wait = float(hdrs.get("retry-after", 2 ** attempt))
                    except ValueError:
                        wait = 2 ** attempt
                    await asyncio.sleep(min(wait, 20))
                    continue
                break
        text = body.decode("utf-8", "replace")[:keep]
        self.store.evidence_put(self.case_id, url, status, text, final)
        return Resp(status, text, final)

    async def tool(self, key: str, name: str, args: list[str], cost: int, timeout: float = 600) -> dict[str, str]:
        """Externes Werkzeug mit Cache und Budget (cost = Zahl seiner Anfragen). Ergebnisdateien werden als Beleg gespeichert."""
        hit = self.store.evidence_get(self.case_id, key)
        if hit:
            return json.loads(hit[1])
        async with self._tool:
            if self.store.requests_used(self.case_id) + cost > self.budget:
                raise BudgetExceeded
            rc, files = await net.run_tool(name, args, timeout)
            # Ein Lauf, waehrend dem der Tunnel ausfiel, hat unvollstaendige Ergebnisse: nicht speichern, spaeter wiederholen
            if not await net.tunnel.refresh():
                raise net.TunnelDown(net.tunnel.error)
        if rc != 0 or not files:
            self.store.evidence_put(self.case_id, key, 0, "", key, cost)
            raise FetchError(f"{name} endete mit Code {rc}")
        self.store.evidence_put(self.case_id, key, 200, json.dumps(files), key, cost)
        return files


async def run_case(store: Store, cid: str, registry: dict, workers: int = 6, ctx: Ctx | None = None):
    case = store.get_case(cid)
    max_depth = case["max_depth"]
    ctx = ctx or Ctx(store, cid, case["budget"])
    store.set_status(cid, "running")
    q: asyncio.Queue = asyncio.Queue()
    queued: set[str] = set()
    for e, d in store.pending(cid, max_depth):
        queued.add(e.id)
        q.put_nowait((e, d))
    stop: dict = {}

    def add(link, depth):
        store.upsert_entity(cid, link.src, depth, True)  # fuehrt neue Attribute der Quelle zusammen
        is_new = store.upsert_entity(cid, link.dst, depth + 1, link.expand)
        store.add_relation(cid, link.src.id, link.dst.id, link.rel, link.source, link.conf, link.evidence)
        if is_new and link.expand and depth + 1 <= max_depth and link.dst.id not in queued:
            queued.add(link.dst.id)
            q.put_nowait((link.dst, depth + 1))

    async def worker():
        while True:
            e, depth = await q.get()
            try:
                if stop:
                    continue
                for fn in registry.get(e.type, []):
                    try:
                        for link in await fn(e, ctx):
                            add(link, depth)
                    except (net.TunnelDown, BudgetExceeded):
                        raise
                    except Exception as x:  # ein defekter Sammler stoppt den Lauf nicht
                        store.log_error(cid, fn.__module__.rsplit(".", 1)[-1], e.id, f"{type(x).__name__}: {x}")
                store.mark_done(cid, e.id)
            except net.TunnelDown as x:
                stop.setdefault("why", ("paused", str(x)))
            except BudgetExceeded:
                stop.setdefault("why", ("budget", ""))
            finally:
                q.task_done()

    tasks = [asyncio.create_task(worker()) for _ in range(workers)]
    await q.join()
    for t in tasks:
        t.cancel()
    store.set_status(cid, stop["why"][0] if stop else "done")
    return stop.get("why")
