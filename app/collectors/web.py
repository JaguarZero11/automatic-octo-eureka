"""Webseite lesen: rel="me"-Links, Profil-Links, mailto, JSON-LD. Beachtet robots.txt."""
import hashlib
import json
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from ..model import Link, domain_ok, ent
from . import profiles

UA_NAME = "research-tool"
MAX_ME, MAX_LINKS, MAX_MAILS = 30, 200, 10  # eine Seite mit tausenden Links darf den Fall nicht aufblaehen
FREEMAIL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com", "gmx.de", "gmx.net",
            "web.de", "icloud.com", "me.com", "proton.me", "protonmail.com", "t-online.de", "freenet.de", "aol.com",
            "posteo.de", "mailbox.org", "tutanota.com", "tuta.io"}
# Kennungen, die eine Seite ihrem Betreiber zuordnen: dieselbe ID auf zwei Seiten heisst meist derselbe Betreiber
TRACKERS = [(re.compile(p), c) for p, c in [
    (r"\bUA-\d{4,10}-\d{1,3}\b", 0.8), (r"\bG-[A-Z0-9]{10}\b", 0.8), (r"\bGTM-[A-Z0-9]{4,8}\b", 0.7),
    (r"\bca-pub-\d{10,20}\b", 0.85), (r"fbq\(\s*['\"]init['\"]\s*,\s*['\"](\d{8,20})['\"]", 0.8)]]
MAX_TRACKERS = 10
GENERIC_LOCAL = {"info", "admin", "contact", "kontakt", "hello", "hallo", "mail", "office", "support", "noreply",
                 "no-reply", "post", "webmaster", "team", "sales", "service"}


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.anchors: list[tuple[str, list[str]]] = []  # (href, rel-Liste)
        self.title = ""
        self._in_title = False
        self._ld: list[str] | None = None
        self.jsonld: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("a", "link") and a.get("href"):
            self.anchors.append((a["href"], (a.get("rel") or "").lower().split()))
        elif tag == "title":
            self._in_title = True
        elif tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self._ld = []

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "script" and self._ld is not None:
            self.jsonld.append("".join(self._ld))
            self._ld = None

    def handle_data(self, data):
        if self._in_title and len(self.title) < 200:
            self.title += data
        if self._ld is not None:
            self._ld.append(data)


def _walk(root, limit=20_000):
    """Alle dicts eines JSON-Baums, ohne Rekursion (tiefe Verschachtelung ist ein Angriff, kein Fehler) und mit Obergrenze."""
    stack = [root]
    while stack and limit > 0:
        o = stack.pop()
        limit -= 1
        if isinstance(o, dict):
            yield o
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)


def parse(html: str, base: str) -> dict:
    p = Page()
    try:
        p.feed(html)
    except Exception:  # kaputtes HTML ist normal
        pass
    me, links, mails, same_as, names = set(), set(), set(), set(), set()
    for href, rel in p.anchors:
        if href.startswith("mailto:"):
            m = href[7:].split("?")[0].strip().lower()
            if "@" in m:
                mails.add(m)
            continue
        url = urljoin(base, href)
        if not url.startswith(("http://", "https://")):
            continue
        (me if "me" in rel else links).add(url)
    for blob in p.jsonld:
        try:
            data = json.loads(blob)
        except (ValueError, RecursionError):  # kaputtes oder absichtlich tief verschachteltes JSON
            continue
        for o in _walk(data):
            t = o.get("@type")
            if t == "Person" or (isinstance(t, list) and "Person" in t):
                if isinstance(o.get("name"), str):
                    names.add(o["name"])
                s = o.get("sameAs")
                same_as.update([s] if isinstance(s, str) else [x for x in (s or []) if isinstance(x, str)])
                if isinstance(o.get("email"), str):
                    mails.add(o["email"].removeprefix("mailto:").lower())
    trackers = {}
    for rx, conf in TRACKERS:
        for m in rx.finditer(html):
            trackers[("pixel:" + m[1]) if rx.groups else m[0]] = conf
    return {"title": " ".join(p.title.split()), "me": me | same_as, "links": links, "mails": mails, "names": names,
            "trackers": dict(list(trackers.items())[:MAX_TRACKERS])}


async def allowed(ctx, url: str) -> bool:
    p = urlsplit(url)
    r = await ctx.get(f"{p.scheme}://{p.netloc}/robots.txt", keep=50_000)
    if r.status != 200:
        return True
    rp = RobotFileParser()
    rp.parse(r.text.splitlines())
    return rp.can_fetch(UA_NAME, url)


async def website(e, ctx):
    if e.type == "url":
        url = e.value
    elif e.type == "domain" and domain_ok(e.value):
        url = f"https://{e.value}/"
    else:
        return []
    if not await allowed(ctx, url):
        raise RuntimeError("robots.txt verbietet den Abruf")
    r = await ctx.get(url, headers={"Accept": "text/html"})
    if r.status != 200:
        return []
    d = parse(r.text, r.url)
    src = ent(e.type, e.value, title=d["title"], person_name=next(iter(d["names"]), None),
              page_hash=hashlib.sha256(r.text.encode()).hexdigest()[:16])
    out = []
    for u in sorted(d["me"])[:MAX_ME]:  # Selbstverknuepfung: staerkstes Signal der Webseite
        t = profiles.profile(u) or profiles.mastodon_like(u) or ent("url", u)
        out.append(Link(src, t, "rel_me", 0.95, "website", r.url))
    for u in sorted(d["links"])[:MAX_LINKS]:  # nur bekannte Profile; beliebige Links waeren Rauschen
        t = profiles.profile(u) or profiles.mastodon_like(u)
        if t:
            out.append(Link(src, t, "links_to", 0.6, "website", r.url))
    for m in sorted(d["mails"])[:MAX_MAILS]:
        out.append(Link(src, ent("email", m), "page_email", 0.7, "website", r.url))
    for t, conf in d["trackers"].items():
        out.append(Link(src, ent("tracker", t), "uses_tracker", conf, "website", r.url, expand=False))
    return out
