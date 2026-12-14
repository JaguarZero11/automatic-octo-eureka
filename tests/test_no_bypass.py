"""Es darf keinen Weg am Tunnel vorbei geben: Netzwerk-Module gibt es nur in net.py."""
import pathlib
import re

FORBIDDEN = re.compile(r"^\s*(?:import|from)\s+(httpx|requests|aiohttp|urllib\.request|socket|http\.client|subprocess|ftplib|smtplib|telnetlib|asyncio\.subprocess)\b")


def test_only_net_py_touches_the_network():
    app = pathlib.Path(__file__).resolve().parent.parent / "app"
    offenders = [f"{p.relative_to(app)}:{i}" for p in app.rglob("*.py") if p.name != "net.py"
                 for i, line in enumerate(p.read_text().splitlines(), 1) if FORBIDDEN.search(line)]
    assert not offenders, offenders
