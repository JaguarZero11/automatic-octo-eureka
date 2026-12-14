# Projektplan: OSINT-Netzwerk-Tool (Arbeitstitel)

Hausarbeit, Schwerpunkt: **ein Tool bauen**. Das Tool sammelt öffentliche Informationen zu einer Person aus mehreren Quellen, verknüpft die Funde und zeigt sie als interaktives Netzwerk im Browser.

| Entscheidung | Wahl |
|---|---|
| Ziele | Personen (die Einwilligung regelt der Autor selbst, außerhalb des Tools) |
| Quellen | Benutzernamen-Suche, E-Mail, offizielle APIs, eigene Domain/Website |
| Stack | Python, FastAPI, SQLite, Cytoscape.js |
| Oberfläche | Web-App mit Eingabe und Live-Graph |
| Rahmen | mehr als 2 Monate, Python und APIs sind bekannt |

---

## 1. Ziel und Forschungsfrage

**Leitfrage für die Arbeit:**
> Wie lassen sich verstreute öffentliche Spuren einer Person automatisiert zu einem Netzwerk verknüpfen, und wie zuverlässig sind die so entstehenden Verbindungen?

Der Kern ist nicht das Abfragen, denn das können Tools wie Sherlock schon. Neu ist der **Graph mit Herkunft und Vertrauenswert** an jeder Kante. Daran lässt sich in der Arbeit messen und diskutieren, was das Tool leistet.

**Muss das Tool können (MVP):**
1. Startwert eingeben: Benutzername, E-Mail oder Domain.
2. Passende Sammler laufen automatisch und liefern neue Funde.
3. Neue Funde werden wieder als Startwert genutzt, bis zu einer festen Tiefe (Standard 2).
4. Gleiche Dinge aus verschiedenen Quellen werden zu einem Knoten zusammengeführt.
5. Der Graph erscheint live im Browser; ein Klick auf Knoten oder Kante zeigt Quelle, Zeitpunkt und Rohdaten.
6. Ein Fall lässt sich speichern, exportieren (JSON) und vollständig löschen.

**Bewusst nicht im MVP:** Login und Mehrbenutzerbetrieb, Scraping hinter Logins, Bilderkennung, KI-Auswertung, Neo4j. Das alles kann im Ausblick-Kapitel stehen.

---

## 2. Datenmodell (das Herzstück)

Alles ist entweder ein **Knoten** (Entity) oder eine **Kante** (Relation). Jede Kante weiß, woher sie kommt.

```
Entity
  id          : str   # deterministisch, z. B. "email:max@example.org"
  type        : str   # username | email | account | domain | ip | url | name | org | location
  value       : str   # normalisiert (klein geschrieben, ohne Leerzeichen)
  attrs       : JSON  # z. B. Avatar-URL, Bio, Erstellungsdatum
  first_seen  : datetime

Relation
  src, dst    : Entity.id
  type        : str   # has_account | links_to | registered_by | resolves_to | same_avatar | mentions ...
  source      : str   # welcher Sammler, z. B. "github_api"
  evidence    : str   # URL oder API-Antwort-Ausschnitt
  confidence  : float # 0..1
  seen_at     : datetime

Case
  id, title, created_at, seeds: [Entity.id], max_depth
```

**Warum deterministische IDs:** Wenn GitHub und Gravatar beide `max@example.org` liefern, entsteht automatisch derselbe Knoten. Das ist die ganze Verknüpfungslogik der ersten Stufe, ohne zusätzlichen Code.

**Vertrauenswert (confidence), Faustregeln:**
| Fund | Wert |
|---|---|
| Plattform-API bestätigt direkt (Profil nennt Website) | 0.9 |
| Benutzername existiert auf Plattform X | 0.5 (gleicher Name ≠ gleiche Person) |
| Gleicher Avatar-Hash auf zwei Konten | 0.8 |
| Gleicher Klarname, sonst nichts | 0.3 |

Mehrere unabhängige Quellen für dieselbe Verbindung erhöhen den Wert: `1 - Π(1 - c_i)`. Das ist eine Zeile Code und eine schöne Formel für die Arbeit.

---

## 3. Quellen (Sammler)

Jeder Sammler ist **eine Python-Funktion**: Eingabe ist ein Entity, Ausgabe eine Liste neuer Entities und Relations. Es gibt keine Klassenhierarchie; ein Dict `{entity_type: [sammler, ...]}` reicht als Registry.

| Sammler | Eingabe | Liefert | Technik / Hinweis |
|---|---|---|---|
| `username_check` | username | account auf Plattform X | Seitenliste aus dem Projekt **WhatsMyName** (JSON, offene Lizenz), HTTP-Status oder Text prüfen |
| `github_api` | username | Name, Blog-URL, Firma, Ort, Twitter-Name, Organisationen | REST-API, mit Token 5.000 Anfragen pro Stunde |
| `gitlab_api`, `keybase_api` | username | Profil, verknüpfte Konten | öffentliche APIs; Keybase-Beweise haben hohen Vertrauenswert |
| `reddit_api` | username | Kontoalter, Karma, verlinkte Profile | OAuth-App nötig |
| `gravatar` | email | Avatar, Profil, verknüpfte Konten | Hash der E-Mail, keine Anmeldung nötig |
| `hibp` | email | Namen der Datenlecks, in denen die Adresse vorkommt | kostenpflichtiger API-Key; nur Lecknamen, keine Passwörter |
| `email_domain` | email | domain | Teil nach dem `@`; Freemail-Anbieter ignorieren |
| `rdap_whois` | domain | Registrar, Datum, ggf. Halter | RDAP statt WHOIS (JSON); Halterdaten in der EU meist geschwärzt |
| `dns` | domain | ip, MX, TXT | `dnspython` |
| `crtsh` | domain | Subdomains | Zertifikats-Logs von crt.sh |
| `website_links` | url | Links zu Social Media, E-Mails im Impressum | `httpx` + `selectolax`; robots.txt beachten |

**Bewusst ausgeschlossen:** Tricks über Passwort-Zurücksetzen-Formulare (wie bei Holehe), Scraping gegen die Nutzungsbedingungen (z. B. Instagram, LinkedIn) und gekaufte Datenbanken. Begründung für die Arbeit: rechtlich angreifbar und nicht reproduzierbar.

Abhängigkeiten: `fastapi`, `uvicorn`, `httpx`, `dnspython`, `selectolax`. SQLite ist in Python eingebaut. Mehr ist nicht nötig.

---

## 4. Ablauf (Pipeline)

```
Startwert ─► Warteschlange ─► passende Sammler (parallel, asyncio)
                 ▲                      │
                 │      neue Entities (Tiefe+1 ≤ max_depth, noch nicht gesehen)
                 └──────────────────────┘
                                        │
                                        ▼
                         SQLite (upsert) ─► WebSocket ─► Browser-Graph
```

- **Breitensuche** mit `seen`-Menge: kein Knoten wird doppelt abgefragt.
- **Tiefenlimit** (Standard 2) gegen Explosion; der Benutzername-Check allein liefert schnell 50+ Konten.
- **Rate-Limit pro Quelle:** ein `asyncio.Semaphore` pro Host genügt.
- **Cache:** gleiche Anfrage innerhalb von 24 h → Antwort aus SQLite statt erneut abfragen. Das schont APIs und macht Demos reproduzierbar.
- **Fehler** eines Sammlers werden gespeichert und in der Oberfläche angezeigt, brechen aber den Lauf nicht ab.

---

## 5. Backend (FastAPI)

| Methode | Pfad | Zweck |
|---|---|---|
| `POST` | `/cases` | Fall anlegen mit Startwerten und Tiefe, Lauf starten |
| `GET` | `/cases/{id}/graph` | ganzer Graph als Cytoscape-JSON |
| `WS` | `/cases/{id}/live` | neue Knoten/Kanten während des Laufs |
| `POST` | `/cases/{id}/expand` | einen Knoten manuell weiter aufklappen |
| `GET` | `/cases/{id}/export` | JSON-Export (für Anhang / Gephi-Konvertierung) |
| `DELETE` | `/cases/{id}` | Fall samt allen Daten löschen |

Speicher: eine SQLite-Datei, drei Tabellen (`entities`, `relations`, `cases`) plus `cache`. Kein ORM nötig, `sqlite3` aus der Standardbibliothek reicht.

Läuft nur lokal (`127.0.0.1`). API-Keys stehen in einer `.env`, die in `.gitignore` steht.

---

## 6. Oberfläche (Cytoscape.js)

Eine einzige HTML-Seite, kein Build-Schritt (Cytoscape.js per `<script>` einbinden):
- Eingabefeld + Typauswahl + Tiefe → „Start“.
- Graph mit Layout `cose` (oder Erweiterung `fcose`); Farbe = Knotentyp, Kantendicke = Vertrauenswert.
- Seitenleiste beim Klick: Attribute, Quelle, Beweis-Link, Zeitpunkt.
- Filter: Vertrauenswert-Regler (z. B. alles unter 0.5 ausblenden), Knotentypen ein/aus.
- Knopf „Aufklappen“ an einem Knoten, „Export“, „Fall löschen“.
- PNG-Export des Graphen über `cy.png()` für die Abbildungen in der Arbeit.

---

## 7. Projektstruktur

```
automatic-octo-eureka/
├── PLAN.md
├── README.md
├── requirements.txt
├── .env.example          # Namen der API-Keys, keine Werte
├── app/
│   ├── main.py           # FastAPI-Routen + WebSocket
│   ├── pipeline.py       # Breitensuche, Rate-Limits, Cache
│   ├── store.py          # SQLite, Upsert, Graph-Export
│   ├── model.py          # Entity/Relation als dataclasses, ID-Normalisierung
│   └── collectors/       # eine Datei pro Quelle
│       ├── __init__.py   # Registry: {typ: [funktionen]}
│       ├── username.py
│       ├── github.py
│       ├── email.py      # gravatar, hibp, domain
│       └── domain.py     # rdap, dns, crtsh, website_links
├── static/
│   └── index.html        # UI + Cytoscape.js
└── tests/
    ├── fixtures/         # gespeicherte API-Antworten
    └── test_*.py
```

---

## 8. Tests und Evaluation

**Tests (pytest):**
- Jeder Sammler gegen **gespeicherte Antworten** in `tests/fixtures/`, damit Tests ohne Internet laufen.
- Normalisierung/IDs: `Max@Example.org ` und `max@example.org` ergeben denselben Knoten.
- Vertrauenswert-Kombination und Tiefenlimit der Pipeline.

**Evaluation für die Arbeit (Kapitel „Ergebnisse“):**
- **Testpersonen:** 3–5 Freiwillige (oder du selbst) mit bekannter „Wahrheit“: Sie notieren vorher, welche Konten wirklich ihnen gehören.
- **Messgrößen:** Precision und Recall der gefundenen Konten, jeweils mit und ohne Vertrauenswert-Filter. Dazu Laufzeit und Anzahl Anfragen pro Fall.
- **Erwartetes Ergebnis zum Diskutieren:** Die Benutzernamen-Suche hat hohen Recall, aber schlechte Precision (Namensgleichheit). Der Vertrauenswert sollte das messbar verbessern. Das ist der Kernbeitrag.
- **Vergleich:** dieselben Startwerte in Sherlock oder SpiderFoot; was findet dein Tool zusätzlich durch die Verknüpfung?

---

## 9. Zeitplan (ca. 10 Wochen)

| Woche | Arbeit | Ergebnis |
|---|---|---|
| 1 | Literatur, verwandte Tools ansehen (Maltego, SpiderFoot, Sherlock), Forschungsfrage festzurren | Gliederung, Kapitel 2 im Entwurf |
| 2 | Datenmodell, SQLite-Store, Pipeline mit einem Dummy-Sammler, erste Tests | Graph als JSON aus der Kommandozeile |
| 3 | Sammler `github`, `username_check` | erste echte Funde |
| 4 | Sammler E-Mail (`gravatar`, `hibp`, Domain) und Domain (`rdap`, `dns`, `crtsh`) | alle Quellen da |
| 5 | FastAPI-Routen, WebSocket, Cache, Rate-Limits | Backend fertig |
| 6 | Oberfläche mit Cytoscape.js, Filter, Seitenleiste, Export | **MVP fertig** |
| 7 | `website_links`, Avatar-Hash-Abgleich, Vertrauenswert-Kombination | Verknüpfungslogik fertig |
| 8 | Evaluation mit Testpersonen, Messwerte, Abbildungen | Kapitel 5 |
| 9 | Schreiben: Umsetzung, Diskussion, Ethik | Rohfassung komplett |
| 10 | Puffer, Korrektur, README, Code aufräumen | Abgabe |

Wenn die Zeit knapp wird, zuerst Woche 7 kürzen. Das MVP aus Woche 6 trägt die Arbeit allein.

---

## 10. Gliederung der Hausarbeit (Vorschlag)

1. **Einleitung**: Motivation, Forschungsfrage, Aufbau
2. **Grundlagen**: OSINT-Begriff und -Zyklus, Graphen und Netzwerkanalyse, verwandte Tools
3. **Recht und Ethik**: DSGVO (Art. 6 Rechtsgrundlage; Art. 9 bei sensiblen Daten; Forschungsprivileg Art. 89), Nutzungsbedingungen der Plattformen, Missbrauchspotenzial (Doxxing/Stalking), Einwilligung der Testpersonen, Datensparsamkeit
4. **Konzept und Umsetzung**: Anforderungen, Datenmodell, Pipeline, Sammler, Oberfläche
5. **Evaluation**: Testaufbau, Precision/Recall, Vergleich mit anderen Tools
6. **Diskussion**: Grenzen (Namensgleichheit, API-Änderungen, geschwärzte WHOIS-Daten), Fehlverknüpfungen, Missbrauchsrisiko
7. **Fazit und Ausblick**: Neo4j, weitere Quellen, Bildabgleich

**Hinweis zu Kapitel 3:** Die Einwilligung regelst du außerhalb des Tools. Halte in der Arbeit trotzdem fest, *wie* du sie eingeholt hast (z. B. schriftlich, mit Umfang und Löschdatum) und dass die Testdaten danach gelöscht wurden. Prüfer fragen bei Personen-OSINT fast sicher danach.

---

## 11. Erste Schritte

1. Klären, ob deine Hochschule/dein Betreuer für Tests an Personen eine Ethik-Freigabe oder Einwilligungsformulare verlangt.
2. API-Zugänge anlegen: GitHub-Token (kostenlos), Reddit-App (kostenlos), HIBP-Key (kostenpflichtig, optional).
3. Woche 2 starten: `model.py`, `store.py`, `pipeline.py` mit Tests.
