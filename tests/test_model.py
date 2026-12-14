from app.model import account, ent, ssh_fingerprint


def test_same_thing_same_id():
    assert ent("email", " Max@Example.ORG ").id == ent("email", "max@example.org").id
    assert ent("username", "@Alice").id == "username:alice"
    assert ent("url", "Example.org/a/#x").value == "https://example.org/a"
    assert account("GitHub", "Alice").id == "account:github:alice"


def test_attrs_are_cut_and_empty_dropped():
    e = ent("name", "x", bio="a" * 1000, none=None, empty="")
    assert len(e.attrs["bio"]) == 300 and "none" not in e.attrs and "empty" not in e.attrs


def test_ssh_fingerprint_matches_github_published_host_key():
    k = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
    assert ssh_fingerprint(k) == "SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU"
    assert ssh_fingerprint("not a key") is None and ssh_fingerprint("ssh-rsa !!!") is None
