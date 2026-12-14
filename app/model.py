"""Knoten (Entity) und Kanten (Link). Gleiche Dinge ergeben dieselbe ID und damit automatisch denselben Knoten."""
import base64
import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

SEED_TYPES = ("username", "email", "url", "domain")
_HANDLE = re.compile(r"[A-Za-z0-9_.\-]{1,64}")
_DOMAIN = re.compile(r"(?=.{1,253}$)[a-z0-9\-]{1,63}(\.[a-z0-9\-]{1,63})+")


def handle_ok(v: str) -> bool:
    """Benutzernamen landen in Abfrage-URLs. Alles ausser diesen Zeichen koennte Pfad oder Host veraendern."""
    return bool(_HANDLE.fullmatch(v))


def domain_ok(v: str) -> bool:
    return bool(_DOMAIN.fullmatch(v))


def norm(type_: str, value: str) -> str:
    v = value.strip()
    if type_ in ("username", "email"):
        return v.lower().removeprefix("@")
    if type_ == "domain":
        return v.lower().rstrip(".")
    if type_ == "account":  # "plattform:handle"
        return v.lower()
    if type_ == "url":
        p = urlsplit(v if "://" in v else "https://" + v)
        return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), p.query, ""))
    return v  # key: Gross-/Kleinschreibung ist Teil des Fingerabdrucks


@dataclass(frozen=True)
class Entity:
    type: str
    value: str
    attrs: dict = field(default_factory=dict, hash=False, compare=False)

    @property
    def id(self) -> str:
        return f"{self.type}:{self.value}"


def ent(type_: str, value: str, **attrs) -> Entity:
    clean = {k: (v[:300] if isinstance(v, str) else v) for k, v in attrs.items() if v not in (None, "")}
    return Entity(type_, norm(type_, value), clean)


def account(platform: str, handle: str, **attrs) -> Entity:
    # shortcut: Konto-ID = Plattform + Handle. Umbenennungen werden spaeter ueber attrs.uid zusammengefuehrt.
    return ent("account", f"{platform}:{handle}", platform=platform, handle=handle, **attrs)


@dataclass
class Link:
    src: Entity
    dst: Entity
    rel: str
    conf: float  # 0..1: wie stark die Quelle die Verbindung belegt
    source: str  # Sammler
    evidence: str = ""  # URL der Antwort
    expand: bool = True  # False: Knoten wird gespeichert, aber nicht weiter abgefragt


def ssh_fingerprint(line: str) -> str | None:
    """'ssh-ed25519 AAAA... kommentar' -> 'SHA256:...' (wie ssh-keygen -l)."""
    parts = line.split()
    if len(parts) < 2 or not parts[0].startswith(("ssh-", "ecdsa-", "sk-")):
        return None
    try:
        blob = base64.b64decode(parts[1], validate=True)
    except ValueError:
        return None
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
