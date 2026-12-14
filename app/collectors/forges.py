"""GitHub und GitLab: Profil, selbst angegebene Links, oeffentliche SSH-Schluessel, Commit-Adressen."""
import os
import re

from ..model import Link, account, ent, handle_ok, ssh_fingerprint
from . import profiles

URL_RE = re.compile(r"https?://[^\s)>\]\"']+")
MAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
NOREPLY = re.compile(r"^(\d+)\+.+@users\.noreply\.github\.com$|@users\.noreply\.", re.I)


def _handle(e, platform):
    h = e.value if e.type == "username" else e.attrs.get("handle") if e.type == "account" and e.attrs.get("platform") == platform else None
    return h if h and handle_ok(h) else None


def declared(acc, url_or_text, conf, source, evidence):
    """Selbst angegebene URL -> Konto bei bekannter Plattform, sonst Webseite."""
    target = profiles.profile(url_or_text)
    if target:
        return Link(acc, target, "declares_link", conf, source, evidence)
    return Link(acc, ent("url", url_or_text), "declares_link", conf, source, evidence)


async def ssh_keys(ctx, acc, host, handle, source):
    r = await ctx.get(f"https://{host}/{handle}.keys")
    if r.status != 200:
        return []
    out = []
    for line in r.text.splitlines()[:20]:
        fp = ssh_fingerprint(line)
        if fp:
            out.append(Link(acc, ent("key", fp, kind=line.split()[0]), "has_key", 0.95, source, r.url, expand=False))
    return out


async def github(e, ctx):
    handle = _handle(e, "github")
    if not handle:
        return []
    headers = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    r = await ctx.get(f"https://api.github.com/users/{handle}", headers)
    if r.status == 404:
        return []
    if r.status != 200:
        raise RuntimeError(f"GitHub antwortet mit {r.status}")
    d = r.json()
    acc = account("github", d["login"], uid=d["id"], name=d.get("name"), bio=d.get("bio"), created_at=d.get("created_at"),
                  location=d.get("location"), company=d.get("company"), url=d.get("html_url"),
                  followers=d.get("followers"), public_repos=d.get("public_repos"))
    if e.type == "username":  # Namensgleichheit ist nur ein Hinweis; Details folgen, wenn das Konto drankommt
        return [Link(e, acc, "handle_match", 0.5, "github", r.url)]
    out = []
    if d.get("blog"):
        out.append(declared(acc, d["blog"], 0.9, "github", r.url))
    if d.get("twitter_username"):
        out.append(Link(acc, account("twitter", d["twitter_username"]), "declares_link", 0.9, "github", r.url))
    if d.get("email"):
        out.append(Link(acc, ent("email", d["email"]), "declares_email", 0.9, "github", r.url))
    for u in URL_RE.findall(d.get("bio") or ""):
        out.append(declared(acc, u, 0.6, "github", r.url))
    for m in MAIL_RE.findall(d.get("bio") or ""):
        out.append(Link(acc, ent("email", m), "declares_email", 0.6, "github", r.url))
    out += await ssh_keys(ctx, acc, "github.com", d["login"], "github")
    ev = await ctx.get(f"https://api.github.com/users/{d['login']}/events/public?per_page=100", headers)
    if ev.status == 200:
        seen = set()
        for event in ev.json():
            for c in (event.get("payload") or {}).get("commits", []):
                mail = ((c.get("author") or {}).get("email") or "").lower()
                # Commit-Adressen sind frei waehlbar (nicht verifiziert): niedriger Wert
                if mail and mail not in seen and not NOREPLY.search(mail):
                    seen.add(mail)
                    out.append(Link(acc, ent("email", mail), "commit_email", 0.4, "github", ev.url))
    return out


async def gitlab(e, ctx):
    handle = _handle(e, "gitlab")
    if not handle:
        return []
    r = await ctx.get(f"https://gitlab.com/api/v4/users?username={handle}")
    if r.status != 200:
        raise RuntimeError(f"GitLab antwortet mit {r.status}")
    users = r.json()
    if not users:
        return []
    d = users[0]
    acc = account("gitlab", d["username"], uid=d.get("id"), name=d.get("name"), url=d.get("web_url"))
    if e.type == "username":
        return [Link(e, acc, "handle_match", 0.5, "gitlab", r.url)]
    pr = await ctx.get(f"https://gitlab.com/api/v4/users/{d['id']}")
    out = []
    if pr.status == 200:
        p = pr.json()
        for f in ("website_url",):
            if p.get(f):
                out.append(declared(acc, p[f], 0.9, "gitlab", pr.url))
        if p.get("twitter"):
            out.append(Link(acc, account("twitter", p["twitter"]), "declares_link", 0.9, "gitlab", pr.url))
        if p.get("public_email"):
            out.append(Link(acc, ent("email", p["public_email"]), "declares_email", 0.9, "gitlab", pr.url))
    out += await ssh_keys(ctx, acc, "gitlab.com", d["username"], "gitlab")
    return out
