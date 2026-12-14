"""Demo mit erfundenen Daten (nur example-Domains). Keine Abfrage ins Netz; nur die Tunnel-PRUEFUNG ist ersetzt.

    python -m tests.demo_server [gate]      # 'gate' startet ohne VPN-Datei (zeigt die Tunnel-Seite)
"""
import sys
import tempfile
import time
from pathlib import Path

import uvicorn

from app import net
from app.model import Link, account, ent
from tests.conftest import GOOD_CONF

tmp = Path(tempfile.mkdtemp())
import os  # noqa: E402
os.environ["DB_PATH"] = str(tmp / "demo.db")
net.VPN_DIR = tmp / "vpn"

from app import main  # noqa: E402

KEY = ent("key", "SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU", kind="ssh-ed25519")
GH, GL = account("github", "alice", uid=42, name="Alice A", bio="Demo-Konto", created_at="2015-01-01"), account("gitlab", "alice77", uid=7)
SITE, MASTO = ent("url", "https://alice.example", title="Alice - Demo"), account("fediverse", "alice@social.example")
MAIL = ent("email", "hi@alice.example")


def L(a, b, rel, c, src, expand=True):
    return Link(a, b, rel, c, src, f"https://{src}.example/demo", expand)


async def step(e, ctx):
    return {
        "username:alice": [L(e, GH, "handle_match", 0.5, "github"), L(e, account("reddit", "alice", site="Reddit"), "handle_match", 0.3, "wmn", False),
                           L(e, account("foosite", "alice", site="FooSite"), "handle_match", 0.3, "wmn", False), L(e, account("gitlab", "alice"), "handle_match", 0.5, "gitlab")],
        "account:github:alice": [L(GH, SITE, "declares_link", 0.9, "github"), L(GH, account("twitter", "alice_t"), "declares_link", 0.9, "github"),
                                 L(GH, KEY, "has_key", 0.95, "github", False), L(GH, ent("email", "alice@work.example"), "commit_email", 0.4, "github")],
        "account:gitlab:alice": [L(e, KEY, "has_key", 0.95, "gitlab", False), L(e, SITE, "declares_link", 0.9, "gitlab")],
        "url:https://alice.example": [L(SITE, MASTO, "rel_me", 0.95, "website"), L(SITE, MAIL, "page_email", 0.7, "website")],
        "email:hi@alice.example": [L(MAIL, account("gravatar", "ab12cd34", name="Alice"), "has_account", 1.0, "gravatar"), L(MAIL, ent("domain", "alice.example"), "email_domain", 0.6, "derive")],
    }.get(e.id, [])


main.REGISTRY = {t: [step] for t in ("username", "account", "url", "email", "domain")}

if "gate" not in sys.argv:
    async def ok():
        return {"ip": "203.0.113.7", "country": "Schweden", "city": "Stockholm", "server": "se-sto-wg-001"}
    net.save_conf(GOOD_CONF)
    net.tunnel._check = ok
    net.tunnel.ok, net.tunnel.info, net.tunnel.checked = True, {"ip": "203.0.113.7", "country": "Schweden", "city": "Stockholm", "server": "se-sto-wg-001"}, time.monotonic() + 1e9

if __name__ == "__main__":
    uvicorn.run(main.app, host="127.0.0.1", port=8765, log_level="warning")
