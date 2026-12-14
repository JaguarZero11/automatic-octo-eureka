"""SQLite. Alles gehoert zu einem Fall und verschwindet mit ihm (ON DELETE CASCADE), auch die Rohantworten."""
import json
import os
import sqlite3
import threading
import time
import uuid

from .model import Entity

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY, title TEXT, seeds TEXT, max_depth INT, budget INT,
  status TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS entities(n INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id TEXT REFERENCES cases(id) ON DELETE CASCADE, id TEXT, type TEXT, value TEXT, attrs TEXT,
  depth INT, expand INT, state TEXT DEFAULT 'new', UNIQUE(case_id, id));
CREATE TABLE IF NOT EXISTS relations(n INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id TEXT REFERENCES cases(id) ON DELETE CASCADE, src TEXT, dst TEXT, type TEXT, source TEXT,
  confidence REAL, evidence TEXT, seen_at REAL, UNIQUE(case_id, src, dst, type, source));
CREATE TABLE IF NOT EXISTS evidence(case_id TEXT REFERENCES cases(id) ON DELETE CASCADE, url TEXT,
  status INT, body TEXT, final_url TEXT, fetched_at REAL, UNIQUE(case_id, url));
CREATE TABLE IF NOT EXISTS errors(n INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id TEXT REFERENCES cases(id) ON DELETE CASCADE, source TEXT, entity TEXT, msg TEXT, at REAL);
"""


class Store:
    def __init__(self, path: str | None = None):
        path = path or os.environ.get("DB_PATH", "/data/osint.db")
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        if "cost" not in {r[1] for r in self.db.execute("PRAGMA table_info(evidence)")}:
            self.db.execute("ALTER TABLE evidence ADD COLUMN cost INT DEFAULT 1")  # Werkzeuglaeufe zaehlen mehrfach
        self.lock = threading.Lock()

    def q(self, sql, *a):
        with self.lock:
            return self.db.execute(sql, a).fetchall()

    # ----- Faelle -----
    def create_case(self, title, seeds: list[Entity], max_depth, budget) -> str:
        cid = uuid.uuid4().hex[:12]
        self.q("INSERT INTO cases VALUES(?,?,?,?,?,?,?)", cid, title, json.dumps([s.id for s in seeds]),
               max_depth, budget, "new", time.time())
        for s in seeds:
            self.upsert_entity(cid, s, 0, True)
        return cid

    def get_case(self, cid):
        r = self.q("SELECT * FROM cases WHERE id=?", cid)
        return dict(r[0]) if r else None

    def list_cases(self):
        return [dict(r) for r in self.q("SELECT id,title,status,created_at,max_depth,budget FROM cases ORDER BY created_at DESC")]

    def set_status(self, cid, status):
        self.q("UPDATE cases SET status=? WHERE id=?", status, cid)

    def delete_case(self, cid):
        self.q("DELETE FROM cases WHERE id=?", cid)

    # ----- Graph -----
    def upsert_entity(self, cid, e: Entity, depth, expand) -> bool:
        """True, wenn der Knoten neu ist. Attribute werden zusammengefuehrt, die geringste Tiefe bleibt."""
        r = self.q("SELECT attrs,depth,expand FROM entities WHERE case_id=? AND id=?", cid, e.id)
        if not r:
            self.q("INSERT INTO entities(case_id,id,type,value,attrs,depth,expand) VALUES(?,?,?,?,?,?,?)",
                   cid, e.id, e.type, e.value, json.dumps(e.attrs), depth, int(expand))
            return True
        merged = {**json.loads(r[0]["attrs"]), **e.attrs}
        self.q("UPDATE entities SET attrs=?, depth=?, expand=? WHERE case_id=? AND id=?", json.dumps(merged),
               min(depth, r[0]["depth"]), int(expand or r[0]["expand"]), cid, e.id)
        return False

    def add_relation(self, cid, src, dst, rel, source, conf, evidence):
        self.q("""INSERT INTO relations(case_id,src,dst,type,source,confidence,evidence,seen_at) VALUES(?,?,?,?,?,?,?,?)
                  ON CONFLICT(case_id,src,dst,type,source) DO UPDATE SET confidence=max(confidence,excluded.confidence),
                  evidence=excluded.evidence, seen_at=excluded.seen_at""",
               cid, src, dst, rel, source, conf, evidence, time.time())

    def pending(self, cid, max_depth):
        rows = self.q("SELECT * FROM entities WHERE case_id=? AND state='new' AND expand=1 AND depth<=? ORDER BY depth,n",
                      cid, max_depth)
        return [(Entity(r["type"], r["value"], json.loads(r["attrs"])), r["depth"]) for r in rows]

    def mark_done(self, cid, eid):
        self.q("UPDATE entities SET state='done' WHERE case_id=? AND id=?", cid, eid)

    def graph(self, cid, n0=0, e0=0):
        with self.lock:  # ein Schnappschuss: eine Kante kommt nie ohne ihre Knoten an
            ns = self.db.execute("SELECT * FROM entities WHERE case_id=? AND n>?", (cid, n0)).fetchall()
            es = self.db.execute("SELECT * FROM relations WHERE case_id=? AND n>?", (cid, e0)).fetchall()
        nodes = [dict(id=r["id"], type=r["type"], value=r["value"], attrs=json.loads(r["attrs"]), depth=r["depth"],
                      state=r["state"], n=r["n"]) for r in ns]
        edges = [dict(id=r["n"], src=r["src"], dst=r["dst"], type=r["type"], source=r["source"],
                      confidence=r["confidence"], evidence=r["evidence"]) for r in es]
        return nodes, edges

    def counts(self, cid):
        g = lambda s: self.q(s, cid)[0][0]  # noqa: E731
        return {"nodes": g("SELECT count(*) FROM entities WHERE case_id=?"),
                "edges": g("SELECT count(*) FROM relations WHERE case_id=?"),
                "requests": g("SELECT coalesce(sum(cost),0) FROM evidence WHERE case_id=?"),
                "errors": g("SELECT count(*) FROM errors WHERE case_id=?"),
                "open": g("SELECT count(*) FROM entities WHERE case_id=? AND state='new' AND expand=1 "
                          "AND depth<=(SELECT max_depth FROM cases WHERE id=entities.case_id)")}

    def weights(self, cid):
        return [dict(src=r["src"], dst=r["dst"], c=r["confidence"], type=r["type"]) for r in
                self.q("SELECT src,dst,confidence,type FROM relations WHERE case_id=?", cid)]

    # ----- Belege und Fehler -----
    def evidence_get(self, cid, url):
        r = self.q("SELECT status,body,final_url FROM evidence WHERE case_id=? AND url=? AND status<>0", cid, url)
        return (r[0]["status"], r[0]["body"], r[0]["final_url"]) if r else None

    def evidence_put(self, cid, url, status, body, final_url, cost=1):
        self.q("INSERT OR REPLACE INTO evidence(case_id,url,status,body,final_url,fetched_at,cost) VALUES(?,?,?,?,?,?,?)",
               cid, url, status, body, final_url, time.time(), cost)

    def log_error(self, cid, source, entity, msg):
        self.q("INSERT INTO errors(case_id,source,entity,msg,at) VALUES(?,?,?,?,?)", cid, source, entity, str(msg)[:300], time.time())

    def errors(self, cid, limit=50):
        return [dict(r) for r in self.q("SELECT source,entity,msg,at FROM errors WHERE case_id=? ORDER BY n DESC LIMIT ?", cid, limit)]

    def requests_used(self, cid):
        return self.q("SELECT coalesce(sum(cost),0) FROM evidence WHERE case_id=?", cid)[0][0]

    def export(self, cid):
        nodes, edges = self.graph(cid)
        return {"case": self.get_case(cid), "nodes": nodes, "edges": edges, "errors": self.errors(cid, 500)}
