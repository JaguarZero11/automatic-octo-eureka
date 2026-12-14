"""Erkennt Profil-Links bekannter Plattformen und macht daraus Konten."""
import re
from urllib.parse import urlsplit

from ..model import account

_H = r"([A-Za-z0-9_.\-]{1,60})"
_PATTERNS = {
    "github.com": ("github", re.compile(rf"^/{_H}/?$")),
    "gitlab.com": ("gitlab", re.compile(rf"^/{_H}/?$")),
    "codeberg.org": ("codeberg", re.compile(rf"^/{_H}/?$")),
    "twitter.com": ("twitter", re.compile(rf"^/{_H}/?$")),
    "x.com": ("twitter", re.compile(rf"^/{_H}/?$")),
    "reddit.com": ("reddit", re.compile(rf"^/(?:u|user)/{_H}/?$")),
    "keybase.io": ("keybase", re.compile(rf"^/{_H}/?$")),
    "bsky.app": ("bluesky", re.compile(rf"^/profile/{_H}/?$")),
    "dev.to": ("devto", re.compile(rf"^/{_H}/?$")),
    "medium.com": ("medium", re.compile(rf"^/@{_H}/?$")),
    "linkedin.com": ("linkedin", re.compile(rf"^/in/{_H}/?$")),
    "instagram.com": ("instagram", re.compile(rf"^/{_H}/?$")),
    "youtube.com": ("youtube", re.compile(rf"^/@{_H}/?$")),
}
# Pfade, die auf diesen Seiten keine Profile sind
_RESERVED = {"about", "login", "join", "pricing", "features", "orgs", "topics", "sponsors", "explore", "settings",
             "marketplace", "notifications", "search", "home", "i", "share", "intent", "privacy", "terms", "help"}


def profile(url: str):
    """URL -> account-Entity oder None."""
    try:
        p = urlsplit(url if "://" in url else "https://" + url)
    except ValueError:
        return None
    host = (p.hostname or "").removeprefix("www.").removeprefix("mobile.")
    hit = _PATTERNS.get(host)
    if not hit:
        return None
    m = hit[1].match(p.path)
    if not m or m[1].lower() in _RESERVED:
        return None
    return account(hit[0], m[1], url=f"https://{host}{p.path}")


def mastodon_like(url: str):
    """https://host/@name -> account (Fediverse). Nur das @-Muster, damit keine beliebigen Seiten durchrutschen."""
    p = urlsplit(url)
    m = re.match(rf"^/@{_H}/?$", p.path)
    if p.scheme in ("http", "https") and m and p.hostname:
        return account("fediverse", f"{m[1]}@{p.hostname.lower()}", url=url)
    return None
