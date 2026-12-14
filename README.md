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

Nach dem ersten Start prüfst du die Isolation selbst (sie ist in der Entwicklungsumgebung nicht getestet worden):

```bash
./scripts/isolation-check.sh
```

Es müssen drei direkte Versuche (TCP zu zwei fremden IPs, DNS-Auflösung) scheitern und der Proxy erreichbar sein.

**Was das nicht abdeckt:** Dein Browser und andere Programme laufen ohne Tunnel. Die Oberfläche lädt deshalb nichts von außen (CSP). Ein GitHub-Token identifiziert dich gegenüber GitHub trotz VPN. Mullvad-IPs werden von manchen Seiten blockiert oder gedrosselt; das Rate-Limit im Tool bleibt trotzdem aktiv.

## Was es abfragt (Stand jetzt)

| Sammler | Eingabe | Liefert |
|---|---|---|
| GitHub | Benutzername / Konto | Profil, selbst angegebene und verknüpfte Konten, SSH- und GPG-Schlüssel (mit E-Mail), Commit-Adressen aus Ereignissen und den neuesten eigenen Repositories |
| GitLab | Benutzername / Konto | Profil, Links, SSH-Schlüssel |
| [Maigret](https://github.com/soxoj/maigret) | Benutzername | Konten auf den `MAIGRET_SITES` (Standard 300) größten Plattformen, liest Profilseiten aus: dort genannte Aliasse und Links (stärker als der bloße Namenstreffer) |
| WhatsMyName | Benutzername | Konten auf bis zu 120 Plattformen (nur ein Hinweis) |
| Gravatar | E-Mail | verifizierte Konten und Links |
| Webseite | Domain / URL | `rel="me"`, Profil-Links, `mailto`, JSON-LD, Tracker-IDs (Google Analytics/GTM/AdSense, Facebook-Pixel: dieselbe ID auf zwei Seiten = meist derselbe Betreiber; beachtet `robots.txt`) |
| DNS (DoH) | Domain | TXT-Verifizierungs-Token (`google-site-verification=…`: dasselbe Token auf zwei Domains verbindet sie) |
| crt.sh | Domain | Subdomains und Domains, die im selben Zertifikat stehen (Sammelzertifikate von Hostern werden ignoriert) |
| RDAP | Domain | Registrierungsdatum, Registrant/Kontakt-Adressen (meist geschwärzt) |
| Ableitung | E-Mail | Benutzername aus dem Teil vor dem `@`, eigene Domain |

Gleiche Dinge ergeben denselben Knoten. Derselbe SSH-Schlüssel auf GitHub und GitLab verbindet beide Konten ohne weitere Logik.

## Oberfläche

Theme „Modern Minimalist“ (Anthrazit, Schiefergrau, Hellgrau; Systemschrift DejaVu Sans, keine Web-Schriften). Hell/Dunkel folgt dem System und lässt sich umschalten.

Drei Ansichten, jeweils per Adresse erreichbar (`#faelle`, `#neu`, `#fall/<id>/netz|funde|verlauf`):
- **Fälle:** Liste aller Suchen mit Status; „Neue Suche“ führt zum Formular (Art des Startwerts, Startwert, unter „Erweitert“ Tiefe und Abfragen).
- **Netz:** Graph mit Filterleiste (Vertrauen, Typen, Cluster) und Detailkarte. Beschriftet werden nur Startknoten, stark verbundene Knoten, die Auswahl samt Nachbarn und bei Zoom alle; der Rest wird abgedimmt.
- **Funde:** sortier- und filterbare Tabelle, ein Klick springt zum Knoten im Netz. **Verlauf:** Fortschritt, Budget, Treffer pro Quelle, letzte Funde, Fehler.

`python -m scripts.build_preview OUT.html` baut eine einzelne Seite mit Beispieldaten zum Ansehen ohne Backend.

## Entwicklung

```bash
pip install -r requirements-dev.txt
python -m pytest              # braucht kein Netz und kein Docker
python -m tests.demo_server   # Demo mit erfundenen Daten auf http://127.0.0.1:8765
```

Die Sammler-Tests laufen gegen **nachgebaute** API-Antworten, nicht gegen mitgeschnittene Originale. Ob GitHub, GitLab, Gravatar und Mullvads Prüf-Endpunkt wirklich so antworten, zeigt erst ein echter Lauf.

## Betrieb hinter einer Domain (z. B. Coolify)

1. Umgebungsvariable setzen: `BASIC_AUTH=benutzer:langes-passwort`. Mit Passwort ist jeder Host erlaubt (Domain oder IP), ohne Passwort nur `localhost`. Das ist Absicht: sonst könnte jeder im Internet deine VPN-Datei ersetzen und Fälle lesen.
2. Die Domain gehört an den Dienst **`tunnel`**, Port **8000** (nicht an `app`: der hat absichtlich nur das interne Netz, das der Proxy nicht erreicht).
3. Bei „Bad Gateway“: (a) Die Domain beim Dienst `tunnel` mit Port eintragen: `https://deine.domain.de:8000`. (b) In Coolify „Connect to Predefined Network“ aktivieren und als Compose-Datei `docker-compose.coolify.yml` wählen; sie hängt `tunnel` ans Netz `coolify`, das der Proxy erreicht. (c) Löst die App `tunnel` nicht auf („Name or service not known“), vergibt Coolify im gemeinsamen Netz Namen mit Zusatz: Setze `PROXY_URL=socks5h://tunnel-ZUSATZ:1080` (und ggf. `UI_FORWARD=app-ZUSATZ:8000`) mit den vollen Containernamen aus Coolify. (d) Die Logs von `tunnel` prüfen: `socat` muss laufen und `app:8000` erreichen.
4. Nur über HTTPS betreiben (Basic-Auth sendet das Passwort bei jeder Anfrage).

## Sicherheitsmodell und Grenzen

- **Externe Werkzeuge (Maigret)** laufen als Unterprozess, ausschließlich über `app/net.py`: immer mit dem Tunnel-Proxy (`socks5h`, Namensauflösung im Tunnel), mit leerer Umgebung (keine Proxy-Variablen, keine Tokens) und nur, wenn der Tunnel gerade bestätigt ist. Ein Lauf, während dem der Tunnel ausfiel, wird verworfen. Geprüft in einem Netzwerk-Namespace ohne Netz: Maigret stellt alle Verbindungen über den Proxy her und löst keine Namen selbst auf. Maigrets Einzelanfragen laufen am Anfragen-Zähler vorbei; ein Lauf wird stattdessen mit `MAIGRET_SITES` Anfragen vom Budget abgezogen. Maigret meldet auch Fehltreffer (Seiten, die jeden Namen „finden“), deshalb bleiben Treffer bei 0,3.

- **Lokal kein Login.** Das Tool ist für einen Nutzer auf einem eigenen Rechner gedacht und lauscht nur auf `127.0.0.1`; hinter einer Domain schützt Basic-Auth (siehe oben). Auf einem Rechner mit mehreren Nutzern kann jeder lokale Prozess die Oberfläche bedienen. Host- und Origin-Prüfung (ohne `BASIC_AUTH`) schützen vor fremden Webseiten im Browser, nicht vor anderen lokalen Nutzern.
- **Der SOCKS-Proxy im Tunnel-Container** ist ohne Passwort. Er ist nur für Container im selben Docker-Netz und den Docker-Host erreichbar; wer dort schon Zugriff hat, kann ihn nutzen, gewinnt aber nur den Mullvad-Ausgang.
- **Fremde Inhalte sind Angreiferdaten.** Benutzernamen und Domains aus Webseiten werden vor dem Einsetzen in URLs streng geprüft, Antworten haben Größen-, Zeit- und Mengengrenzen, und Anzeige läuft nur über `textContent`. Wer eine Seite betreibt, die das Tool besucht, sieht trotzdem Mullvads IP und kann daraus schließen, dass jemand recherchiert.
- **Gespeicherte Daten sind unverschlüsselt** (Docker-Volume `data`). „Fall löschen“ entfernt sie aus der Datenbank, nicht aus Backups oder Dateisystem-Resten.
- Cytoscape.js (3.35.1) liegt als Datei im Repo; die CSP erlaubt dessen `<style>` per Hash. Bei einem Versionswechsel muss der Hash in `app/main.py` neu bestimmt werden.

## Datenschutz

Alles gehört zu einem Fall, und „Fall löschen“ entfernt Knoten, Kanten, Rohantworten und Fehler vollständig. Es werden keine Leak-Datenbanken genutzt (Begründung in PLAN.md). Wen du untersuchst und mit welcher Einwilligung, regelst du außerhalb des Tools; halte es in der Arbeit fest.
