# Verknüpfungs-Netz

Ein OSINT-Werkzeug für eine Hausarbeit: Es fragt öffentliche Quellen nach einem Startwert ab (Benutzername, E-Mail, Domain, Webseite), verbindet die Funde zu einem Netzwerk und zeigt es im Browser. Jede Verbindung kennt ihre Quelle, ihren Beleg und einen Vertrauenswert.

Der Plan, die Suchebenen und die Methodik stehen in [PLAN.md](PLAN.md).

## Start

```bash
docker compose up --build
```

Dann `http://localhost:8000` öffnen. Die Seite verlangt zuerst eine **WireGuard-Datei von Mullvad** (bei Mullvad unter „WireGuard-Konfiguration“ erzeugen). Ohne bestätigten Mullvad-Ausgang startet keine Suche.

Optional: ein GitHub-Token in `.env` (siehe `.env.example`). Er hebt das Limit von 60 auf 5000 Abfragen pro Stunde, aber GitHub weiß dann, wer abfragt.

## Der Tunnel ist Pflicht

```
Browser ──► tunnel-Container ──► app-Container          (Oberfläche, nur 127.0.0.1)
            wireproxy (WireGuard)   Netz "internal": keine Route ins Internet
                 │
                 └──► Mullvad ──► Internet               (alle Abfragen, auch DNS)
```

- Der **app-Container hat keine Route ins Internet**. Er erreicht nur den SOCKS5-Proxy im Tunnel-Container, und dort geht alles durch WireGuard.
- `app/net.py` ist der einzige Ort, der Netzwerk-Clients baut. Ein Test (`tests/test_no_bypass.py`) schlägt fehl, wenn ein anderes Modul Netzwerk-Bibliotheken importiert.
- Vor jedem Lauf und danach alle 30 Sekunden prüft das Tool über Mullvads Verbindungs-Check, dass der Ausgang ein Mullvad-Server ist. Fällt der Tunnel aus, hält der Lauf an und lässt sich später fortsetzen.
- Die hochgeladene Datei wird streng geprüft (nur bekannte Felder, kein `PostUp`), mit Rechten `0600` gespeichert, nie geloggt und nie ausgegeben.

**Was das nicht abdeckt:** Dein Browser und andere Programme laufen ohne Tunnel. Die Oberfläche lädt deshalb nichts von außen (CSP). Ein GitHub-Token identifiziert dich gegenüber GitHub trotz VPN. Mullvad-IPs werden von manchen Seiten blockiert oder gedrosselt; das Rate-Limit im Tool bleibt trotzdem aktiv.

## Was es abfragt (Stand jetzt)

| Sammler | Eingabe | Liefert |
|---|---|---|
| GitHub | Benutzername / Konto | Profil, selbst angegebene Links, öffentliche SSH-Schlüssel, Commit-Adressen |
| GitLab | Benutzername / Konto | Profil, Links, SSH-Schlüssel |
| WhatsMyName | Benutzername | Konten auf bis zu 120 Plattformen (nur ein Hinweis) |
| Gravatar | E-Mail | verifizierte Konten und Links |
| Webseite | Domain / URL | `rel="me"`, Profil-Links, `mailto`, JSON-LD (beachtet `robots.txt`) |
| Ableitung | E-Mail | Benutzername aus dem Teil vor dem `@`, eigene Domain |

Gleiche Dinge ergeben denselben Knoten. Derselbe SSH-Schlüssel auf GitHub und GitLab verbindet beide Konten ohne weitere Logik.

## Entwicklung

```bash
pip install -r requirements-dev.txt
python -m pytest              # braucht kein Netz und kein Docker
python -m tests.demo_server   # Demo mit erfundenen Daten auf http://127.0.0.1:8765
```

Die Sammler-Tests laufen gegen **nachgebaute** API-Antworten, nicht gegen mitgeschnittene Originale. Ob GitHub, GitLab, Gravatar und Mullvads Prüf-Endpunkt wirklich so antworten, zeigt erst ein echter Lauf.

## Datenschutz

Alles gehört zu einem Fall, und „Fall löschen“ entfernt Knoten, Kanten, Rohantworten und Fehler vollständig. Es werden keine Leak-Datenbanken genutzt (Begründung in PLAN.md). Wen du untersuchst und mit welcher Einwilligung, regelst du außerhalb des Tools; halte es in der Arbeit fest.
