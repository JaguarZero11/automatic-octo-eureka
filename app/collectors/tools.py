"""Benutzernamen-Suche mit Maigret (rund 3000 Seiten, liest Profilseiten aus). Laeuft nur ueber net.run_tool, also durch den Tunnel."""
import json
import os
import re

from ..model import Link, account, ent, handle_ok
from . import profiles

SITES = int(os.environ.get("MAIGRET_SITES", "300"))  # Anzahl Seiten = Kosten im Budget
SKIP = {"github", "gitlab"}  # dafuer gibt es eigene, genauere Sammler
MAX_PER_ACCOUNT = 5


def _slug(name: str) -> str:
    return re.sub(r"\W", "", name.lower())


def parse(report: str, e) -> list[Link]:
    """Maigret-JSON (Seite -> Treffer) -> Links. Nur Treffer mit Status Claimed stehen im Bericht."""
    try:
        data = json.loads(report)
    except ValueError:
        return []
    username = e.value
    out = []
    for site, hit in (data.items() if isinstance(data, dict) else []):
        if not isinstance(hit, dict) or _slug(site) in SKIP:
            continue
        url = hit.get("url_user") or (hit.get("status") or {}).get("url") or ""
        if not url.startswith(("http://", "https://")):
            continue
        acc = profiles.profile(url) or account(_slug(site), username, site=site, url=url)
        out.append(Link(e, acc, "handle_match", 0.3, "maigret", url, expand=False))
        # Was die Profilseite selbst ueber sich sagt: deutlich staerker als der blosse Namenstreffer
        names = [n for n in (hit.get("ids_usernames") or {}) if isinstance(n, str) and handle_ok(n) and n.lower() != username.lower()]
        links = [u for u in (hit.get("ids_links") or []) if isinstance(u, str) and u.startswith(("http://", "https://"))]
        for n in names[:MAX_PER_ACCOUNT]:
            out.append(Link(acc, ent("username", n), "declares_alias", 0.6, "maigret", url))
        for u in links[:MAX_PER_ACCOUNT]:
            target = profiles.profile(u)
            out.append(Link(acc, target or ent("url", u), "declares_link", 0.6, "maigret", url, ))
    return out


async def maigret(e, ctx):
    if e.type != "username" or not handle_ok(e.value) or e.value.startswith("-"):
        return []
    args = ["--no-autoupdate", "--no-recursion", "--top-sites", str(SITES), "--timeout", "10", "--retries", "1",
            "-n", "30", "--no-progressbar", "--no-color", "--folderoutput", "{dir}", "-J", "simple", "--", e.value]
    files = await ctx.tool(f"tool:maigret:{e.value}:{SITES}", "maigret", args, SITES)
    report = next((t for n, t in files.items() if n.endswith("_simple.json")), "")
    return parse(report, e)
