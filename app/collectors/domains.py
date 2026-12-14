"""Domain-Quellen: DNS-TXT (Verifizierungs-Token), Zertifikats-Logs (crt.sh) und RDAP. Alles ueber ctx.get, also durch den Tunnel."""
import re
from urllib.parse import quote

from ..model import Link, domain_ok, ent
from ..pipeline import FetchError

DOH = "https://cloudflare-dns.com/dns-query?name={}&type={}"
MAX_SUBS, MAX_TOKENS, MAX_SAN_CERT = 25, 15, 10
# Token wie google-site-verification=..., MS=ms12345, facebook-domain-verification=...: der Betreiber der Domain hat sie selbst eingetragen
TOKEN = re.compile(r"^(?:[a-z0-9._-]*verification[a-z0-9._-]*|ms|docusign|have-i-been-pwned-verification|_github-pages-challenge[a-z0-9_-]*)=\S{6,200}$", re.I)
SHARED_HOSTING = ("cloudflaressl.com", "cloudflare.com", "herokuapp.com", "azurewebsites.net", "amazonaws.com")
ROLES_WITH_PEOPLE = {"registrant", "administrative", "technical"}


def _json(r):
    try:
        return r.json() if r.status == 200 else None
    except ValueError:
        return None  # z. B. abgeschnittene Antwort


async def dns_tokens(e, ctx):
    d = _json(await ctx.get(DOH.format(e.value, "TXT"), {"Accept": "application/dns-json"}))
    out, attrs = [], {}
    for a in (d or {}).get("Answer", []):
        txt = "".join(re.findall(r'"([^"]*)"', a.get("data", ""))) or str(a.get("data", "")).strip('"')
        if TOKEN.match(txt):
            out.append(txt)
        elif txt.startswith("v=spf1"):
            attrs["spf"] = txt
    src = ent("domain", e.value, **attrs)
    return [Link(src, ent("token", t), "dns_token", 0.85, "dns", DOH.format(e.value, "TXT"), expand=False) for t in sorted(set(out))[:MAX_TOKENS]]


async def certificates(e, ctx):
    url = f"https://crt.sh/?q={quote('%.' + e.value)}&output=json&deduplicate=Y"
    r = await ctx.get(url, keep=2_000_000)
    d = _json(r)
    if d is None:
        raise RuntimeError(f"crt.sh nicht auswertbar ({r.status})")
    subs, related = set(), set()
    for rec in d if isinstance(d, list) else []:
        names = {n.strip().lower().removeprefix("*.") for n in str(rec.get("name_value", "")).split("\n") if n.strip()}
        if len(names) > MAX_SAN_CERT:  # Sammelzertifikate von Hostern sagen nichts ueber den Besitzer
            names = {n for n in names if n == e.value or n.endswith("." + e.value)}
        for n in names:
            if not domain_ok(n) or any(n.endswith(h) for h in SHARED_HOSTING):
                continue
            if n.endswith("." + e.value):
                subs.add(n)
            elif n != e.value:
                related.add(n)
    out = [Link(e, ent("domain", n), "subdomain", 0.9, "crt.sh", url, expand=False) for n in sorted(subs)[:MAX_SUBS]]
    out += [Link(e, ent("domain", n), "shares_certificate", 0.5, "crt.sh", url, expand=False) for n in sorted(related)[:MAX_SUBS]]
    return out


async def rdap(e, ctx):
    url = f"https://rdap.org/domain/{e.value}"
    d = _json(await ctx.get(url))
    if not isinstance(d, dict):
        return []
    out, attrs = [], {}
    events = {x.get("eventAction"): x.get("eventDate") for x in d.get("events", []) if isinstance(x, dict)}
    attrs["registered"] = events.get("registration")
    for ent_ in d.get("entities", []):
        if not isinstance(ent_, dict) or not ROLES_WITH_PEOPLE & set(ent_.get("roles", [])):
            continue
        fields = {f[0]: f[3] for f in (ent_.get("vcardArray") or [None, []])[1] if isinstance(f, list) and len(f) > 3}
        if fields.get("org") or fields.get("fn"):
            attrs["registrant"] = str(fields.get("org") or fields.get("fn"))
        mail = fields.get("email")
        if isinstance(mail, str) and "@" in mail:
            out.append(mail.lower())
    src = ent("domain", e.value, **attrs)
    return [Link(src, ent("email", m), "registrant_email", 0.7, "rdap", url) for m in sorted(set(out))[:5]]


async def domain_info(e, ctx):
    if e.type != "domain" or not domain_ok(e.value):
        return []
    out = []
    for fn in (dns_tokens, certificates, rdap):
        try:
            out += await fn(e, ctx)
        except (RuntimeError, FetchError):  # ein unzuverlaessiger Dienst (crt.sh) darf die anderen nicht blockieren
            continue
    return out
