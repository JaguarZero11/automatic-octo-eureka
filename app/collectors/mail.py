"""E-Mail: Gravatar-Profil (verifizierte Konten) und abgeleitete Kandidaten (Benutzername, eigene Domain)."""
import hashlib

from ..model import Link, account, domain_ok, ent, handle_ok
from . import profiles
from .web import FREEMAIL, GENERIC_LOCAL


async def derive(e, ctx):
    """Reine Ableitung, keine Abfrage: Teil vor dem @ als Benutzername, eigene Domain als Webseite."""
    local, _, domain = e.value.partition("@")
    out = []
    local = local.split("+")[0]
    if len(local) >= 3 and local not in GENERIC_LOCAL and handle_ok(local):
        out.append(Link(e, ent("username", local), "local_part", 0.2, "derive"))
    if domain_ok(domain) and domain not in FREEMAIL:
        out.append(Link(e, ent("domain", domain), "email_domain", 0.6, "derive"))
    return out


async def gravatar(e, ctx):
    h = hashlib.sha256(e.value.encode()).hexdigest()
    r = await ctx.get(f"https://api.gravatar.com/v3/profiles/{h}")
    if r.status == 404:
        return []
    if r.status != 200:
        raise RuntimeError(f"Gravatar antwortet mit {r.status}")
    d = r.json()
    acc = account("gravatar", h[:16], name=d.get("display_name"), location=d.get("location"), url=d.get("profile_url"),
                  avatar_url=d.get("avatar_url"))
    out = [Link(e, acc, "has_account", 1.0, "gravatar", r.url)]
    for v in d.get("verified_accounts") or []:
        u = v.get("url")
        if u:
            out.append(Link(acc, profiles.profile(u) or ent("url", u), "verified_account", 0.95, "gravatar", r.url))
    for v in d.get("links") or []:
        u = v.get("url")
        if u:
            out.append(Link(acc, profiles.profile(u) or ent("url", u), "declares_link", 0.8, "gravatar", r.url))
    return out
