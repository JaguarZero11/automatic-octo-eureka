from .mail import derive, gravatar
from .forges import github, gitlab
from .web import website
from .usernames import wmn
from .tools import maigret
from .domains import domain_info

# Eintrag pro Entity-Typ. Jeder Sammler prueft selbst, ob die Entity zu ihm passt.
REGISTRY = {
    "username": [github, gitlab, wmn, maigret],
    "account": [github, gitlab],
    "email": [gravatar, derive],
    "url": [website],
    "domain": [website, domain_info],
}
