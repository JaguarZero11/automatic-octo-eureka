"""Pflicht-Tunnel. Einziger Ort im Projekt, der Netzwerk-Clients baut.

Der App-Container hat keine Route ins Internet (Docker-Netz `internal`). Er erreicht nur den SOCKS5-Proxy des
Tunnel-Containers. Hier kommt dazu: Ohne bestaetigten Mullvad-Ausgang gibt `client()` nur einen Fehler zurueck.
Einen Rueckfall auf direkte Verbindungen gibt es nicht.
"""
import asyncio
import base64
import binascii
import ipaddress
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

import httpx

TransportError = httpx.TransportError  # damit andere Module httpx nicht importieren muessen

VPN_DIR = Path(os.environ.get("VPN_DIR", "/vpn"))
PROXY_URL = os.environ.get("PROXY_URL", "socks5h://tunnel:1080")
CHECK_URL = os.environ.get("TUNNEL_CHECK_URL", "https://am.i.mullvad.net/json")
CHECK_EVERY = 30  # Sekunden, solange der Tunnel steht
RETRY_EVERY = 3  # Sekunden, solange er nicht steht
STALE_AFTER = 90  # aelter als das: Tunnel gilt als ungeprueft
UA = "Mozilla/5.0 (compatible; research-tool; +local)"


def conf_path() -> Path:
    return VPN_DIR / "wg.conf"


class TunnelDown(Exception):
    pass


# ---------- WireGuard-Datei pruefen und ablegen ----------

_ALLOWED = {
    "interface": {"privatekey", "address", "dns", "mtu"},
    "peer": {"publickey", "presharedkey", "endpoint", "allowedips", "persistentkeepalive"},
}
_REQUIRED = {"interface": {"privatekey", "address"}, "peer": {"publickey", "endpoint", "allowedips"}}
_ENDPOINT = re.compile(r"^(\[[0-9a-fA-F:]+\]|[A-Za-z0-9.\-]+):(\d{1,5})$")


def _key32(v: str, name: str):
    try:
        ok = len(base64.b64decode(v, validate=True)) == 32
    except (binascii.Error, ValueError):
        ok = False
    if not ok:
        raise ValueError(f"{name} ist kein gueltiger WireGuard-Schluessel")


def validate_conf(text: str) -> dict:
    """Prueft eine WireGuard-Datei streng. Gibt eine Zusammenfassung ohne Schluessel zurueck.

    Alles ausser einer festen Liste von Feldern wird abgelehnt, vor allem PostUp/PreUp & Co.:
    `wg-quick` wuerde sie als Root ausfuehren.
    """
    if len(text) > 8192:
        raise ValueError("Datei ist zu gross")
    sections: list[tuple[str, dict]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("["):
            name = line.strip("[] ").lower()
            if name not in _ALLOWED:
                raise ValueError(f"Abschnitt [{name}] ist nicht erlaubt")
            sections.append((name, {}))
            continue
        if not sections or "=" not in line:
            raise ValueError("Zeile ausserhalb eines Abschnitts oder ohne '='")
        k, v = (s.strip() for s in line.split("=", 1))
        k = k.lower()
        if k not in _ALLOWED[sections[-1][0]]:
            raise ValueError(f"Feld '{k}' ist nicht erlaubt")
        if k in sections[-1][1]:  # sonst koennten wireproxy und diese Pruefung verschiedene Werte lesen
            raise ValueError(f"Feld '{k}' kommt doppelt vor")
        sections[-1][1][k] = v
    names = [n for n, _ in sections]
    if names.count("interface") != 1 or names.count("peer") != 1:
        raise ValueError("Erwartet genau einen [Interface]- und einen [Peer]-Abschnitt")
    for name, d in sections:
        missing = _REQUIRED[name] - d.keys()
        if missing:
            raise ValueError(f"[{name}] fehlt: {', '.join(sorted(missing))}")
    iface = next(d for n, d in sections if n == "interface")
    peer = next(d for n, d in sections if n == "peer")
    _key32(iface["privatekey"], "PrivateKey")
    _key32(peer["publickey"], "PublicKey")
    if "presharedkey" in peer:
        _key32(peer["presharedkey"], "PresharedKey")
    try:
        for a in iface["address"].split(","):
            ipaddress.ip_interface(a.strip())
        for a in iface.get("dns", "").split(","):
            if a.strip():
                ipaddress.ip_address(a.strip())
        nets = [ipaddress.ip_network(a.strip(), strict=False) for a in peer["allowedips"].split(",")]
    except ValueError as e:
        raise ValueError(f"Ungueltige Adresse: {e}") from None
    if not any(n.prefixlen == 0 and n.version == 4 for n in nets):
        raise ValueError("AllowedIPs muss 0.0.0.0/0 enthalten (voller Tunnel)")
    m = _ENDPOINT.match(peer["endpoint"])
    if not m or not 0 < int(m[2]) < 65536:
        raise ValueError("Endpoint muss host:port sein")
    return {"endpoint": peer["endpoint"]}


def save_conf(text: str) -> dict:
    info = validate_conf(text)
    p = conf_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text.replace("\r\n", "\n").strip() + "\n")
    os.replace(tmp, p)
    return info


def delete_conf():
    conf_path().unlink(missing_ok=True)
    tunnel.reset("Kein VPN geladen")


# ---------- Tunnel-Zustand ----------

async def _mullvad_check() -> dict:
    try:
        async with httpx.AsyncClient(proxy=PROXY_URL, trust_env=False, timeout=10) as c:
            r = await c.get(CHECK_URL)
            r.raise_for_status()
            d = r.json()
    except httpx.ConnectError as e:  # der Proxy selbst fehlt, nicht das Ziel
        raise RuntimeError(f"Tunnel-Container nicht erreichbar ({PROXY_URL}): {e}. Laeuft er, und liegt er im selben Netz?") from None
    if not d.get("mullvad_exit_ip"):
        raise RuntimeError("Der Ausgang ist kein Mullvad-Server")
    return {"ip": d.get("ip"), "country": d.get("country"), "city": d.get("city"), "server": d.get("mullvad_exit_ip_hostname")}


class Tunnel:
    def __init__(self, check=_mullvad_check):
        self._check = check
        self.reset("Kein VPN geladen")

    def reset(self, error: str):
        self.ok, self.info, self.error, self.checked = False, {}, error, 0.0

    @property
    def has_conf(self) -> bool:
        return conf_path().exists()

    def fresh(self) -> bool:
        return self.ok and time.monotonic() - self.checked < STALE_AFTER

    def require(self):
        if not self.fresh():
            raise TunnelDown(self.error or "Tunnel nicht geprueft")

    async def refresh(self) -> bool:
        if not self.has_conf:
            self.reset("Kein VPN geladen")
            return False
        try:
            info = await self._check()
        except Exception as e:  # jede Art von Fehler heisst: Tunnel nicht bestaetigt
            self.reset(f"{type(e).__name__}: {e}"[:200])
            return False
        self.ok, self.info, self.error, self.checked = True, info, "", time.monotonic()
        return True

    async def watch(self):
        while True:
            await self.refresh()
            await asyncio.sleep(CHECK_EVERY if self.ok else RETRY_EVERY)

    def status(self) -> dict:
        return {"has_conf": self.has_conf, "ok": self.fresh(), "info": self.info, "error": self.error}


tunnel = Tunnel()

# ---------- Der einzige HTTP-Client ----------

_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    tunnel.require()
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            proxy=PROXY_URL, trust_env=False, follow_redirects=True, max_redirects=5,
            timeout=httpx.Timeout(15, connect=10), headers={"User-Agent": UA},
        )
    return _client


async def fetch(url: str, headers: dict | None = None, max_bytes: int = 500_000):
    """GET mit Groessenlimit. Gibt (status, body, endgueltige_url, header) zurueck."""
    if not url.startswith(("http://", "https://")):
        raise ValueError("nur http(s)")
    async with asyncio.timeout(30):  # Gesamtzeit: ein langsam troepfelnder Server haelt sonst eine Verbindung ewig
        async with client().stream("GET", url, headers=headers) as r:
            buf = bytearray()
            async for chunk in r.aiter_bytes():
                buf += chunk
                if len(buf) > max_bytes:
                    break
            return r.status_code, bytes(buf[:max_bytes]), str(r.url), r.headers


# ---------- Externe Werkzeuge (einziger Ort fuer Unterprozesse) ----------

# Feste Liste: Programm, Option fuer den SOCKS-Proxy. Nichts anderes wird gestartet.
TOOLS = {"maigret": (os.environ.get("MAIGRET_BIN", "maigret"), "--proxy")}


async def run_tool(name: str, args: list[str], timeout: float = 600) -> tuple[int, dict[str, str]]:
    """Startet ein Werkzeug ausschliesslich mit dem Tunnel-Proxy und leerer Umgebung (keine *_PROXY-Variablen,
    kein Token). '{dir}' in args wird zum Arbeitsordner. Gibt (Rueckgabecode, {Dateiname: Inhalt}) zurueck."""
    tunnel.require()
    binary, proxy_flag = TOOLS[name]
    work = tempfile.mkdtemp(prefix=f"{name}-")
    try:
        argv = [a.replace("{dir}", work) for a in args]
        argv[:0] = [proxy_flag, PROXY_URL]  # vor "--", sonst waere es ein Benutzername
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": work, "LANG": "C.UTF-8"}
        p = await asyncio.create_subprocess_exec(binary, *argv, cwd=work, env=env, stdin=asyncio.subprocess.DEVNULL,
                                                 stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        try:
            async with asyncio.timeout(timeout):
                rc = await p.wait()
        except TimeoutError:
            p.kill()
            await p.wait()
            rc = -9
        files = {}
        for f in Path(work).rglob("*"):
            if f.is_file() and f.stat().st_size <= 20_000_000:
                files[f.name] = f.read_text("utf-8", "replace")
        return rc, files
    finally:
        shutil.rmtree(work, ignore_errors=True)
