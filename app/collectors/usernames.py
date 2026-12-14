"""Benutzernamen-Suche ueber die WhatsMyName-Liste. Ein Treffer ist nur ein Hinweis (gleicher Name != gleiche Person)."""
import asyncio
import os
import re

from ..model import Link, account, handle_ok
from ..net import TunnelDown
from ..pipeline import BudgetExceeded

LIST_URL = "https://raw.githubusercontent.com/WebBreacher/WhatsMyName/main/wmn-data.json"
SKIP = {"github", "gitlab"}  # dafuer gibt es eigene Sammler
MAX_SITES = int(os.environ.get("WMN_MAX_SITES", "120"))
CATEGORIES = set(os.environ.get("WMN_CATEGORIES", "coding,social,tech,blog,forum,hobby").split(","))


def exists(site: dict, status: int, body: str) -> bool:
    """Treffer, wenn Status und Text zum 'Konto existiert'-Muster passen und das 'fehlt'-Muster nicht vorkommt."""
    if status != site.get("e_code"):
        return False
    if site.get("e_string") and site["e_string"] not in body:
        return False
    if site.get("m_string") and site["m_string"] in body:
        return False
    return True


def pick(sites: list[dict]) -> list[dict]:
    ok = [s for s in sites if s.get("cat") in CATEGORIES and not s.get("post_body") and s.get("uri_check")
          and re.sub(r"\W", "", s.get("name", "").lower()) not in SKIP]
    return ok[:MAX_SITES]


async def wmn(e, ctx):
    if e.type != "username" or not handle_ok(e.value):
        return []
    lst = await ctx.get(LIST_URL, keep=3_000_000)
    if lst.status != 200:
        raise RuntimeError(f"WhatsMyName-Liste nicht erreichbar ({lst.status})")
    sites = pick(lst.json().get("sites", []))

    async def one(s):
        url = s["uri_check"].replace("{account}", e.value)
        r = await ctx.get(url, keep=20_000)
        if not exists(s, r.status, r.text):
            return None
        slug = re.sub(r"\W", "", s["name"].lower())
        pretty = (s.get("uri_pretty") or url).replace("{account}", e.value)
        return Link(e, account(slug, e.value, site=s["name"], url=pretty), "handle_match", 0.3, "wmn", url, expand=False)

    res = await asyncio.gather(*(one(s) for s in sites), return_exceptions=True)
    for r in res:  # Tunnel- und Budgetfehler muessen den Lauf anhalten
        if isinstance(r, (TunnelDown, BudgetExceeded)):
            raise r
    return [r for r in res if isinstance(r, Link)]
