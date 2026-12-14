import asyncio
import base64
import os
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analysis, net
from .collectors import REGISTRY
from .model import SEED_TYPES, domain_ok, ent, handle_ok
from .pipeline import run_case
from .store import Store

STATIC = Path(__file__).resolve().parent.parent / "static"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
store: Store = None  # type: ignore  # wird im lifespan gesetzt
tasks: dict[str, asyncio.Task] = {}


def _hostname(hostport: str) -> str | None:
    try:
        return urlsplit("//" + hostport).hostname
    except ValueError:
        return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global store
    store = Store()
    for c in store.list_cases():  # Prozess war weg, waehrend ein Lauf aktiv war
        if c["status"] == "running":
            store.set_status(c["id"], "paused")
    watcher = asyncio.create_task(net.tunnel.watch())
    yield
    watcher.cancel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    """Schutz vor fremden Webseiten im selben Browser (DNS-Rebinding, CSRF): nur Host und Origin 'localhost'."""
    hosts = LOCAL_HOSTS | {_hostname(re.sub(r"^https?://", "", h.strip().lower())) for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()}
    if _hostname(request.headers.get("host", "")) not in hosts:
        return PlainTextResponse("Host nicht erlaubt", status_code=403)
    if hosts != LOCAL_HOSTS:  # erreichbar ueber eine Domain: ohne Passwort wird nichts ausgeliefert
        want = os.environ.get("BASIC_AUTH", "")
        if ":" not in want:
            return PlainTextResponse("ALLOWED_HOSTS ist gesetzt, aber BASIC_AUTH (benutzer:passwort) fehlt", status_code=403)
        got = request.headers.get("authorization", "")
        try:
            ok = got.startswith("Basic ") and secrets.compare_digest(base64.b64decode(got[6:]), want.encode())
        except ValueError:
            ok = False
        if not ok:
            return PlainTextResponse("Anmeldung erforderlich", status_code=401, headers={"WWW-Authenticate": 'Basic realm="osint"'})
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD") and origin and _hostname(re.sub(r"^https?://", "", origin)) not in hosts:
        return PlainTextResponse("Origin nicht erlaubt", status_code=403)
    resp = await call_next(request)
    # sha256: das <style>, das Cytoscape 3.35.1 beim Start einfuegt. Bei einem Versionswechsel neu bestimmen.
    resp.headers["Content-Security-Policy"] = ("default-src 'none'; script-src 'self'; style-src 'self'; style-src-elem 'self' 'sha256-pgvDUBa4IjFA2yuSJ2cqcyxmNYJMborsd0ORcRv9vw8='; style-src-attr 'unsafe-inline'; img-src 'self' data:; "
                                               "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------- VPN ----------

@app.get("/api/vpn")
def vpn_status():
    return net.tunnel.status()


@app.put("/api/vpn")
async def vpn_upload(request: Request):
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > 10_000:
            raise HTTPException(413, "Datei ist zu gross")
    body = raw.decode("utf-8", "replace")
    try:
        info = net.save_conf(body)
    except ValueError as e:
        raise HTTPException(422, str(e))
    net.tunnel.reset("Verbinde ...")
    return {"saved": True, **info}


@app.delete("/api/vpn")
def vpn_delete():
    net.delete_conf()
    return {"deleted": True}


# ---------- Faelle ----------

class SeedIn(BaseModel):
    type: Literal["username", "email", "url", "domain"]
    value: str = Field(min_length=1, max_length=200)


class CaseIn(BaseModel):
    title: str | None = Field(default=None, max_length=80)
    seeds: list[SeedIn] = Field(min_length=1, max_length=5)
    max_depth: int = Field(default=3, ge=1, le=4)
    budget: int = Field(default=400, ge=10, le=2000)


def _case(cid: str) -> dict:
    c = store.get_case(cid)
    if not c:
        raise HTTPException(404, "Fall nicht gefunden")
    return c


def _start(cid: str):
    if cid in tasks and not tasks[cid].done():
        return
    tasks[cid] = asyncio.create_task(run_case(store, cid, REGISTRY))


def _need_tunnel():
    if not net.tunnel.fresh():
        raise HTTPException(409, f"Tunnel nicht bereit: {net.tunnel.error}")


@app.post("/api/cases")
async def create_case(body: CaseIn):
    _need_tunnel()
    seeds = []
    for s in body.seeds:
        if s.type not in SEED_TYPES:
            raise HTTPException(422, "Unbekannter Typ")
        if s.type == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", s.value.strip()):
            raise HTTPException(422, "Keine gueltige E-Mail-Adresse")
        v = ent(s.type, s.value)
        if (s.type == "username" and not handle_ok(v.value)) or (s.type == "domain" and not domain_ok(v.value)):
            raise HTTPException(422, "Zeichen nicht erlaubt (Benutzername: Buchstaben, Ziffern, . _ -; Domain: z. B. example.org)")
        seeds.append(v)
    cid = store.create_case(body.title or seeds[0].value, seeds, body.max_depth, body.budget)
    _start(cid)
    return {"id": cid}


@app.get("/api/cases")
def list_cases():
    return store.list_cases()


@app.get("/api/cases/{cid}")
def case_status(cid: str):
    c = _case(cid)
    return {**c, "counts": store.counts(cid), "errors": store.errors(cid, 20)}


@app.get("/api/cases/{cid}/graph")
def graph(cid: str, n: int = 0, e: int = 0):
    _case(cid)
    nodes, edges = store.graph(cid, n, e)
    return {"nodes": nodes, "edges": edges, "n": max([x["n"] for x in nodes], default=n),
            "e": max([x["id"] for x in edges], default=e)}


@app.get("/api/cases/{cid}/clusters")
def clusters(cid: str, min_conf: float = 0.6):
    _case(cid)
    return analysis.clusters(store.weights(cid), min_conf)


@app.post("/api/cases/{cid}/resume")
async def resume(cid: str):
    _case(cid)
    _need_tunnel()
    _start(cid)
    return {"ok": True}


@app.get("/api/cases/{cid}/export")
def export(cid: str):
    _case(cid)
    return JSONResponse(store.export(cid), headers={"Content-Disposition": f'attachment; filename="case-{cid}.json"'})


@app.delete("/api/cases/{cid}")
def delete(cid: str):
    _case(cid)
    t = tasks.pop(cid, None)
    if t and not t.done():
        t.cancel()
    store.delete_case(cid)
    return {"deleted": True}


# ---------- Oberflaeche ----------

@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
