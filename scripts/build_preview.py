"""Baut eine einzelne HTML-Datei zum Ansehen der Oberflaeche mit Beispieldaten (ohne Backend, ohne Netz).

    python -m scripts.build_preview OUT.html

Laeuft den Demo-Fall (tests/demo_server) einmal durch und legt dessen API-Antworten in die Seite; ein kleines fetch()
ersetzt das Backend. Nur erfundene Daten.
"""
import asyncio
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


async def collect():
    import os
    import tests.demo_server  # noqa: F401,E402  (setzt DB, Tunnel und Beispiel-Sammler)
    from app import main
    from fastapi.testclient import TestClient
    os.environ.setdefault("PREVIEW", "1")
    with TestClient(main.app, base_url="http://localhost") as c:
        cid = c.post("/api/cases", json={"seeds": [{"type": "username", "value": "alice"}], "max_depth": 3, "budget": 1500}).json()["id"]
        for _ in range(60):
            case = c.get(f"/api/cases/{cid}").json()
            if case["status"] == "done":
                break
            await asyncio.sleep(0.2)
        data = {"vpn": c.get("/api/vpn").json(), "cases": c.get("/api/cases").json(), "case": case, "graph": c.get(f"/api/cases/{cid}/graph").json(),
                "clusters": c.get(f"/api/cases/{cid}/clusters?min_conf=0.5").json(), "id": cid}
    return data


SHIM = """<script>
(() => {
  const D = %s, real = window.fetch;
  const ok = (b) => Promise.resolve(new Response(JSON.stringify(b), { status: 200, headers: { 'Content-Type': 'application/json' } }));
  window.fetch = (u, o = {}) => {
    const p = String(u).replace(/\\?.*$/, ''), m = (o.method || 'GET').toUpperCase();
    if (p === '/api/vpn') return ok(D.vpn);
    if (p === '/api/cases' && m === 'GET') return ok(D.cases);
    if (p === '/api/cases') return ok({ id: D.id });
    if (p === '/api/cases/' + D.id) return ok(m === 'DELETE' ? {} : D.case);
    if (p.endsWith('/graph')) return ok(/[?&]n=0(&|$)/.test(String(u)) ? D.graph : { nodes: [], edges: [], n: D.graph.n, e: D.graph.e });
    if (p.endsWith('/clusters')) return ok(D.clusters);
    return ok({});
  };
})();
</script>"""


def build(out: Path):
    data = asyncio.run(collect())
    html = (ROOT / "static/index.html").read_text()
    css = (ROOT / "static/app.css").read_text()
    cy = (ROOT / "static/vendor/cytoscape.min.js").read_text()
    js = (ROOT / "static/app.js").read_text()
    html = html.replace('<link rel="stylesheet" href="/static/app.css">', f"<style>{css}</style>")
    html = html.replace("<title>Verknüpfungs-Netz</title>", '<title>Verknüpfungs-Netz (Vorschau)</title>\n<meta name="claude:search" content="Vorschau einer Oberfläche zum Verknüpfen öffentlicher Konten und Quellen als Netz. Zeigt ein erfundenes Beispiel mit Benutzername, Konten, Domain und Schlüsseln, eine Fundtabelle und einen Fortschrittsbereich. Schlichtes Anthrazit-Design mit Hell/Dunkel-Umschalter, Fallliste, Netz-, Funde- und Verlauf-Ansicht; Netzwerkgraph, Knotenübersicht, Dashboard.">')
    html = re.sub(r'<script src="/static/vendor/cytoscape.min.js"></script>\s*<script src="/static/app.js"></script>',
                  lambda m: SHIM % json.dumps(data) + f"\n<script>{cy}</script>\n<script>{js}</script>", html)
    out.write_text(html)
    print(out, len(html) // 1024, "KB")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
