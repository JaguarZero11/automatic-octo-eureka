import asyncio
import json

from app.collectors import forges as gh, mail, profiles, usernames as wmn, web
from app.model import account, ent
from app.pipeline import Resp

KEYLINE = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl test"
FP = "key:SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU"


class FakeCtx:
    """Antwortet aus einem Dict {url-Anfang: (status, text)}, sonst 404."""

    def __init__(self, responses):
        self.responses, self.requested = responses, []

    async def get(self, url, headers=None, keep=0):
        self.requested.append(url)
        for prefix, (status, text) in self.responses.items():
            if url.startswith(prefix):
                return Resp(status, text if isinstance(text, str) else json.dumps(text), url)
        return Resp(404, "", url)


def run(fn, e, ctx):
    return asyncio.run(fn(e, ctx))


GH_USER = {"login": "Alice", "id": 42, "name": "Alice A", "bio": "hi, see https://alice.example and mail me@alice.example",
           "blog": "https://alice.example", "twitter_username": "alice_t", "email": None, "location": "Berlin",
           "html_url": "https://github.com/Alice", "followers": 3, "public_repos": 5, "created_at": "2015-01-01T00:00:00Z"}
GH_EVENTS = [{"payload": {"commits": [{"author": {"name": "A", "email": "Alice@Work.example"}},
                                      {"author": {"name": "A", "email": "42+Alice@users.noreply.github.com"}}]}}]


def gh_ctx():
    return FakeCtx({"https://api.github.com/users/Alice/events": (200, GH_EVENTS), "https://api.github.com/users/alice": (200, GH_USER),
                    "https://github.com/Alice.keys": (200, KEYLINE + "\ngarbage line\n")})


def test_github_username_gives_only_handle_match():
    out = run(gh.github, ent("username", "alice"), gh_ctx())
    assert [(l.rel, l.dst.id, l.conf) for l in out] == [("handle_match", "account:github:alice", 0.5)]
    assert out[0].dst.attrs["uid"] == 42


def test_github_account_details_links_keys_and_emails():
    out = run(gh.github, account("github", "alice"), gh_ctx())
    got = {(l.rel, l.dst.id) for l in out}
    assert ("declares_link", "url:https://alice.example") in got
    assert ("declares_link", "account:twitter:alice_t") in got
    assert ("declares_email", "email:me@alice.example") in got
    assert ("has_key", FP) in got
    assert ("commit_email", "email:alice@work.example") in got
    assert not any("noreply" in l.dst.id for l in out)  # Noreply-Adressen sind keine Personenmerkmale
    assert next(l for l in out if l.rel == "has_key").expand is False
    assert next(l for l in out if l.rel == "commit_email").conf < 0.5  # frei waehlbar, nicht verifiziert


def test_github_404_and_other_types_give_nothing():
    assert run(gh.github, ent("username", "nobody"), FakeCtx({})) == []
    assert run(gh.github, ent("email", "a@b.org"), FakeCtx({})) == []


def test_same_ssh_key_on_two_platforms_is_one_node():
    ctx = FakeCtx({"https://gitlab.com/api/v4/users?": (200, [{"id": 7, "username": "alice77", "name": "A"}]),
                   "https://gitlab.com/api/v4/users/7": (200, {"website_url": "alice.example"}),
                   "https://gitlab.com/alice77.keys": (200, KEYLINE)})
    out = run(gh.gitlab, account("gitlab", "alice77"), ctx)
    assert FP in {l.dst.id for l in out}  # identische ID wie bei GitHub: der Graph verbindet beide Konten


def test_profile_recognition():
    assert profiles.profile("https://github.com/alice").id == "account:github:alice"
    assert profiles.profile("https://www.twitter.com/Bob/").id == "account:twitter:bob"
    assert profiles.profile("https://github.com/features") is None
    assert profiles.profile("https://github.com/alice/repo") is None
    assert profiles.profile("https://example.org/alice") is None
    assert profiles.mastodon_like("https://social.example/@carol").id == "account:fediverse:carol@social.example"


HTML = """<html><head><title> Alice  Page </title>
<link rel="me" href="https://social.example/@alice">
<script type="application/ld+json">{"@type":"Person","name":"Alice A","sameAs":["https://github.com/alice"],"email":"mailto:Hi@Alice.example"}</script>
</head><body>
<a rel="me noopener" href="https://example.net/alice-profile">me</a>
<a href="/about">about</a><a href="https://twitter.com/alice_t">tw</a><a href="https://random.example/x">x</a>
<a href="mailto:Contact@alice.example?subject=x">mail</a><a href="javascript:void(0)">js</a></body></html>"""


def test_website_parse_and_links():
    d = web.parse(HTML, "https://alice.example/")
    assert d["title"] == "Alice Page" and d["names"] == {"Alice A"}
    assert d["me"] == {"https://social.example/@alice", "https://example.net/alice-profile", "https://github.com/alice"}
    assert d["mails"] == {"contact@alice.example", "hi@alice.example"}
    ctx = FakeCtx({"https://alice.example/robots.txt": (404, ""), "https://alice.example": (200, HTML)})
    out = run(web.website, ent("url", "https://alice.example/"), ctx)
    rel = {(l.rel, l.dst.id) for l in out}
    assert ("rel_me", "account:github:alice") in rel and ("rel_me", "account:fediverse:alice@social.example") in rel
    assert ("links_to", "account:twitter:alice_t") in rel
    assert not any("random.example" in l.dst.id for l in out)  # beliebige Links sind Rauschen
    assert out[0].src.attrs["person_name"] == "Alice A"


def test_website_respects_robots_txt():
    ctx = FakeCtx({"https://alice.example/robots.txt": (200, "User-agent: *\nDisallow: /\n"), "https://alice.example": (200, HTML)})
    try:
        run(web.website, ent("domain", "alice.example"), ctx)
        raise AssertionError("haette verweigern muessen")
    except RuntimeError as e:
        assert "robots" in str(e)
    assert "https://alice.example/" not in ctx.requested


def test_email_derive_skips_generic_and_freemail():
    out = run(mail.derive, ent("email", "max.mustermann+shop@own-domain.de"), None)
    assert {(l.rel, l.dst.id) for l in out} == {("local_part", "username:max.mustermann"), ("email_domain", "domain:own-domain.de")}
    assert run(mail.derive, ent("email", "info@gmail.com"), None) == []


def test_gravatar_verified_accounts():
    prof = {"display_name": "Alice", "profile_url": "https://gravatar.com/alice", "verified_accounts": [{"url": "https://github.com/alice"}],
            "links": [{"url": "https://alice.example"}]}
    out = run(mail.gravatar, ent("email", "a@b.org"), FakeCtx({"https://api.gravatar.com/v3/profiles/": (200, prof)}))
    assert {(l.rel, l.dst.id) for l in out} >= {("verified_account", "account:github:alice"), ("declares_link", "url:https://alice.example")}
    assert run(mail.gravatar, ent("email", "a@b.org"), FakeCtx({})) == []


def test_wmn_rule_and_checks():
    site = {"name": "Foo Site", "uri_check": "https://foo.example/u/{account}", "e_code": 200, "e_string": "Profile", "m_string": "not found",
            "cat": "social", "uri_pretty": "https://foo.example/@{account}"}
    assert wmn.exists(site, 200, "Profile of x") and not wmn.exists(site, 404, "Profile") and not wmn.exists(site, 200, "Profile not found")
    assert not wmn.exists(site, 200, "something else")
    assert wmn.pick([site, {**site, "post_body": "x"}, {**site, "cat": "adult"}, {**site, "name": "GitHub"}]) == [site]
    lst = {"sites": [site, {**site, "name": "Bar", "uri_check": "https://bar.example/{account}"}]}
    ctx = FakeCtx({wmn.LIST_URL: (200, lst), "https://foo.example/u/alice": (200, "Profile of alice"), "https://bar.example/alice": (200, "nope")})
    out = run(wmn.wmn, ent("username", "alice"), ctx)
    assert [(l.dst.id, l.conf, l.expand) for l in out] == [("account:foosite:alice", 0.3, False)]


def test_untrusted_handles_never_reach_a_url():
    ctx = FakeCtx({})
    for bad in ["a/../../repos/x", "a?b=1", "evil.example/x#", "a@evil.example"]:
        assert run(gh.github, ent("username", bad), ctx) == [] and run(gh.gitlab, ent("username", bad), ctx) == []
        assert run(wmn.wmn, ent("username", bad), ctx) == []
    assert ctx.requested == []
    # abgeleitet aus fremden mailto:-Links
    out = run(mail.derive, ent("email", "a/../b@evil.example/path"), None)
    assert out == []


def test_domain_from_untrusted_email_cannot_change_the_request_url():
    ctx = FakeCtx({})
    assert run(web.website, ent("domain", "evil.com/path?x"), ctx) == [] and ctx.requested == []


def test_page_with_thousands_of_links_is_capped():
    links = "".join(f'<a rel="me" href="https://social.example/@u{i}">x</a><a href="https://github.com/p{i}">y</a>' for i in range(2000))
    ctx = FakeCtx({"https://big.example/robots.txt": (404, ""), "https://big.example": (200, f"<html><body>{links}</body></html>")})
    out = run(web.website, ent("url", "https://big.example"), ctx)
    assert len(out) == web.MAX_ME + web.MAX_LINKS


def test_deeply_nested_json_ld_does_not_break_parsing():
    deep = "[" * 5000 + "]" * 5000
    d = web.parse(f'<script type="application/ld+json">{deep}</script><a rel="me" href="https://social.example/@a">x</a>', "https://x.example/")
    assert d["me"] == {"https://social.example/@a"}  # der Rest der Seite wird trotzdem gelesen
