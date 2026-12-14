# Projektplan v2: Verknüpfungs-Netz (Account-Linking)

Hausarbeit, Schwerpunkt **ein Tool bauen**. Das Tool verbindet Konten und Merkmale aus öffentlichen Quellen zu einem Netzwerk und misst, welche harmlosen Signale Pseudonyme verraten.

## 1. Ziel und Forschungsfrage

> Welche öffentlich sichtbaren Signale reichen aus, um pseudonyme Konten plattformübergreifend derselben Person zuzuordnen, und wie zuverlässig ist das?

Der Beitrag ist nicht das Abfragen (das können Sherlock & Co.), sondern: **Graph mit Beleg und gelerntem Vertrauenswert je Kante, Auswertung nach Ebenen und eine Rangliste, welche Ebene am meisten verrät.**

## 2. Entscheidungen

| Thema | Entscheidung |
|---|---|
| Fokus | Account-Linking über viele Ebenen (Abschnitt 5) |
| Betrieb | Docker; **Mullvad-WireGuard-Datei ist Pflicht** (Abschnitt 3) |
| Stack | Python, FastAPI, SQLite (Fall-Modus), DuckDB/Parquet (Korpus-Modus, geplant), Cytoscape.js |
| Oberfläche | Web-App, Design nach Emil Kowalskis Regeln (ease-out unter 300 ms, kein Animieren häufiger Aktionen) |
| Einwilligung | regelt der Autor außerhalb des Tools; wird in der Arbeit dokumentiert |
| Leak-Daten | **nicht genutzt** (Abschnitt 6) |

## 3. Architektur: Tunnel als Pflicht

```
Browser ─► tunnel (wireproxy, WireGuard) ─► app (FastAPI)     Netz "internal": keine Route ins Internet
                 └────► Mullvad ─► Internet                    alle Abfragen, auch DNS (socks5h)
```

- Der App-Container erreicht das Internet **nur** über den SOCKS5-Proxy des Tunnel-Containers. Das ist ein Kill-Switch durch Aufbau, nicht durch Disziplin.
- `app/net.py` baut als einziges Modul HTTP-Clients; ein Test verbietet Netzwerk-Imports überall sonst.
- Prüfung über Mullvads Verbindungs-Check vor jedem Lauf und alle 30 s. Tunnel weg → Lauf pausiert, fortsetzbar.
- Upload-Prüfung der `.conf`: feste Feldliste, kein `PostUp`/`PreUp`, `AllowedIPs` mit `0.0.0.0/0`, Rechte `0600`, nie geloggt.
- Lokale Oberfläche: Host- und Origin-Prüfung (DNS-Rebinding/CSRF), CSP ohne externe Ziele, Fremddaten nur als `textContent`.
- Browser-Verkehr läuft nicht im Tunnel. Deshalb lädt die Seite nichts von außen.

## 4. Datenmodell

- **Knoten** (`username`, `account`, `email`, `url`, `domain`, `key`, …) mit deterministischer ID nach Normalisierung. Gleiche Dinge aus zwei Quellen sind automatisch derselbe Knoten.
- **Kanten**: `rel`, Quelle, Beleg-URL, Vertrauenswert 0..1, Zeitpunkt. Rohantworten bleiben pro Fall gespeichert, damit sich Sammler später **ohne neue Abfrage** neu auswerten lassen.
- **Konten** sind `plattform:handle`; die stabile Plattform-ID (`uid`) steht als Attribut, damit Umbenennungen später zusammengeführt werden (Ebene 24).
- Niedrig-spezifische Werte (Ort, Firma) werden **Attribute, keine Knoten**, sonst entstehen Hubs wie „Berlin“, die alles verbinden.
- `expand=false` für Knoten, die gespeichert, aber nicht weiter abgefragt werden (z. B. Schlüssel, schwache Namenstreffer).

## 5. Suchebenen

Stufen nach Tiefe: **T0** exakt, **T1** unscharf und seltenheitsgewichtet, **T2** technische Metadaten, **T3** statistisches Verhalten, **T4** Struktur und Zeit gekoppelt. ✅ = gebaut, ◐ = teilweise, ○ = geplant.

| # | Ebene | Stufe | Stand |
|---|---|---|---|
| 1 | Benutzername (Varianten, Seltenheit) | T1 | ◐ Treffer ohne Seltenheitsmodell |
| 2 | Anzeigename (unscharf) | T1 | ○ |
| 3 | E-Mail / Gravatar-Hash | T0 | ◐ Gravatar-Profil |
| 4 | SSH-Schlüssel, PGP-Fingerprint | T0 | ◐ SSH (GitHub, GitLab) |
| 5 | Selbstverknüpfung (`rel="me"`, Keybase, Bluesky-Domain) | T0 | ◐ `rel="me"`, JSON-LD |
| 6 | Gemeinsame URLs | T0 | ✅ |
| 7 | Avatar (Wahrnehmungs-Hash) | T1 | ○ |
| 8 | Bio-Text | T1 | ○ |
| 9, 10 | Ort, Kontoalter | T1 | ○ (als Attribute vorhanden) |
| 11 | Git-Commits (Autor, Zeitzone) | T2 | ◐ Commit-Adressen |
| 12 | Website-Infrastruktur (Tracking-IDs, Hoster) | T2 | ○ |
| 13, 14 | Paket-Register, Software-Spuren | T2 | ○ |
| 15 | Aktivitätszeiten | T3 | ○ |
| 16 | Schreibstil (Stilometrie) | T3 | ○ |
| 17, 18 | Sprache, Interessen | T3 | ○ |
| 19 | Soziale Überschneidung (Follower) | T4 | ○ |
| 20, 21 | Interaktionen, Koautoren | T4 | ○ |
| 22, 23 | Historie, Umbenennungen | T4 | ○ |
| 24 | Stabile Plattform-IDs | T0 | ◐ als Attribut |
| 25 | Migrations-/Alias-Links (Mastodon `moved`, Bluesky-Handle-Verlauf, Keyoxide) | T0 | ○ |
| 26 | E-Mail-Teil vor dem `@` als Benutzername | T1 | ✅ |
| 27 | Dokument-Metadaten (PDF/Office/EXIF) | T2 | ○ optional |
| 28 | Website-Fingerabdrücke (Favicon, Zertifikat, Nameserver, ASN) | T2 | ○ |
| 29 | Code-Stilometrie (Caliskan-Islam et al. 2015) | T3 | ○ |
| 30 | Commit-Stil und Zeitzonen-Verlauf (Sommerzeit) | T3 | ○ |
| 31 | Aktivitäts-Übergabe, zeitliche Kopplung | T4 | ○ |
| 32 | Semantische Einbettungen (Bio, Beiträge) | T3 | ○ |
| 33 | Seltene gemeinsame Objekte (IDF-gewichtet) | T4 | ○ |
| 34 | Graph-Abgleich mit Startpunkten (seed-and-extend) | T4 | ○ |
| 35 | Öffentliche Archive (Mailinglisten, Wikipedia) | T4 | ○ |
| 36, 37 | Wallet-Adressen, öffentliche Register | T1 | ○ optional, nur öffentliche Personen |
| 38 | Negativ-Filter (Standardavatare, Allerweltsnamen) | T1 | ○ |

Nur zum Diskutieren, nicht bauen: Ortsbestimmung aus Fotos, Rückschlüsse auf das Privatleben, Abgleich mit Leak-Inhalten.

## 6. Betriebsarten und Daten

**Fall-Modus** (gebaut): einzelne Person, Live-Graph, Abfragen durch den Tunnel.

**Korpus-Modus** (geplant): Training und Auswertung auf großen **öffentlichen Datensätzen mit bekannter Wahrheit**. Die Dumps lädst du selbst herunter und legst sie in einen Ordner; der Importer liest nur lokale Dateien (der App-Container hat ohnehin kein Internet).

| Quelle | Wahrheit für Paare |
|---|---|
| Wikidata-Dump (CC0) | von der Community gepflegte Kontoverknüpfungen öffentlicher Personen |
| Stack-Exchange-Dump (CC BY-SA) | Profil verlinkt das GitHub-Konto |
| GH Archive / Software Heritage | Commit-Autoren, Zeitzonen, Umbenennungen |
| Common Crawl | `rel="me"`-Links und Impressen im großen Maßstab |
| OpenAlex / ORCID, SNAP | Koautoren-Netz, Graph-Abgleich |

Lizenzen und Nutzungsbedingungen sind pro Quelle noch zu prüfen.

**Warum keine Leak-Datenbanken:** Beschaffen und Nutzen kann strafbar sein (in Deutschland u. a. § 202d StGB, Datenhehlerei; keine Rechtsberatung), die Daten bleiben personenbezogen, sie machen aus dem Verknüpfen von Pseudonymen ein Dossier samt Zugangsdaten, sie sind nicht reproduzierbar und für die Forschungsfrage nicht nötig. Zulässig und geplant: **Have I Been Pwned** liefert nur die *Namen* der Datenlecks einer E-Mail (kein Inhalt, keine Passwörter), nur für Adressen, die abgefragt werden dürfen.

## 7. Methodik

1. **Gelernter, kalibrierter Score** statt `1 − Π(1 − cᵢ)` (setzt unabhängige Signale voraus). Logistische Regression als Baseline, Gradient Boosting zum Vergleich, danach Platt/isotonische Kalibrierung. Kalibrierungskurve als Abbildung.
2. **Kandidatensuche (Blocking)** statt n² Paare: Namensvarianten, Avatar-Hash, gemeinsame URLs.
3. **Schwere negative Paare** („Namensvettern“: gleicher Name, verschiedene Personen) und realistisches Verhältnis; Auswertung mit Precision-Recall, nicht nur ROC.
4. **Keine Label-Leckage:** beim Verstecken des Links dürfen Profil-URL und Bio die Antwort nicht enthalten; Aufteilung in Training/Test **nach Personen**.
5. **Clustering** mit Correlation Clustering und Ausschlussregeln statt transitiver Hülle (A≈B, B≈C ⇏ A≈C). Aktuell: einfache Komponenten ab einem Schwellwert.
6. **Zeit im Modell:** Kanten mit „gültig von/bis“ und „beobachtet am“.
7. **Erklärbarkeit:** SHAP-Werte pro Kante; das Modell darf „weiß nicht“ ausgeben.
8. **Ablation:** Ebene für Ebene weglassen und die Verschlechterung messen → Rangliste der Ebenen (Hauptergebnis).
9. **Gegenprobe / Selbst-Audit:** wie gut hält jede Ebene gegen bewusste Gegenmaßnahmen; Prüfmodus für die eigenen Konten.
10. **Grenze der Aussage:** Quellen sind überwiegend Entwickler-Plattformen; Ergebnisse gelten nicht für die Allgemeinbevölkerung.

## 8. Stand und nächste Schritte

**Gebaut:** Docker-Aufbau mit Pflicht-Tunnel, VPN-Upload und -Prüfung, Datenmodell, Speicher, Pipeline (pausier- und fortsetzbar, Budget, Rate-Limit pro Host), Sammler (GitHub inkl. GPG/verknüpfte Konten/Repo-Commits, GitLab, Maigret, WhatsMyName, Gravatar, Webseite inkl. Tracker-IDs, Domain: DNS-Token/crt.sh/RDAP, Ableitung), Cluster, Web-Oberfläche, 67 Tests.

**Nicht gebaut oder nicht geprüft:** Docker-Build und Netzisolation (kein Docker-Daemon in der Entwicklungsumgebung), echte Mullvad-Verbindung, echte Antworten der Quellen.

1. Echter Lauf auf dem eigenen Rechner: Docker-Build, Mullvad-Datei, Netzisolations-Test (`docker compose exec app` darf keine direkte Verbindung aufbauen).
2. Sammler gegen echte Antworten prüfen und Fixtures aus Mitschnitten ersetzen.
3. Korpus-Modus: Importer für Wikidata und Stack Exchange, Paare mit bekannter Wahrheit.
4. Seltenheitsmodell für Benutzernamen, Merkmale T1, Training, Ablation, Auswertung.
5. Weitere Ebenen nach Plan, zuerst 24, 25, 7, 15, 30, 33, 34.

## 9. Gliederung der Hausarbeit

1. Einleitung, Forschungsfrage
2. Grundlagen: OSINT, Entity Resolution, Graphen, verwandte Arbeiten (Perito 2011, Goga 2013/2015, Narayanan 2009/2012, Caliskan-Islam 2015)
3. Recht und Ethik: DSGVO, Nutzungsbedingungen, Missbrauchspotenzial, Einwilligung und deren Dokumentation, Datensparsamkeit, Verzicht auf Leak-Daten
4. Konzept und Umsetzung: Anforderungen, Tunnel, Datenmodell, Pipeline, Ebenen
5. Evaluation: Korpus, Metriken, Ablation, Vergleich mit Sherlock/SpiderFoot
6. Diskussion: Grenzen, Fehlverknüpfungen, Gegenmaßnahmen
7. Fazit und Ausblick

Die Literaturangaben stammen aus dem Gedächtnis und sind vor dem Zitieren zu prüfen.
