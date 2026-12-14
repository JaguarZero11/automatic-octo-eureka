import base64
import time

import pytest

from app import net
from app.store import Store

KEY = base64.b64encode(bytes(range(32))).decode()
KEY2 = base64.b64encode(bytes(range(1, 33))).decode()

# Form wie eine Mullvad-Datei (Schluessel und Endpoint sind erfunden)
GOOD_CONF = f"""[Interface]
# Device: test
PrivateKey = {KEY}
Address = 10.66.1.2/32,fc00:bbbb:bbbb:bb01::3:102/128
DNS = 10.64.0.1

[Peer]
PublicKey = {KEY2}
AllowedIPs = 0.0.0.0/0,::0/0
Endpoint = 193.32.127.66:51820
"""


@pytest.fixture
def vpn_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(net, "VPN_DIR", tmp_path / "vpn")
    return tmp_path / "vpn"


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "t.db"))


@pytest.fixture
def tunnel_ok(vpn_dir, monkeypatch):
    """Tunnel gilt als bestaetigt (der Check ist ersetzt, die Datei existiert)."""
    async def ok():
        return {"ip": "1.2.3.4", "country": "Sweden", "city": "Stockholm", "server": "se-sto-wg-001"}
    net.save_conf(GOOD_CONF)
    monkeypatch.setattr(net.tunnel, "_check", ok)
    net.tunnel.ok, net.tunnel.info, net.tunnel.error, net.tunnel.checked = True, {"city": "Stockholm"}, "", time.monotonic()
    yield net.tunnel
    net.tunnel.reset("test ende")
