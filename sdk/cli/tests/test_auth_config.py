import os
import stat

from helpers import err, ok

from huf_cli import config

GRANT = {
    "device_code": "dc",
    "user_code": "ABCD-1234",
    "verification_uri": "https://x.test/huf/cli-login",
    "interval": 1,
    "expires_in": 600,
}
TOKEN = {
    "token_type": "api_key",
    "api_key": "SECRET",
    "user": "a@b.c",
    "scopes": ["runs:read"],
    "expires_at": "2027-01-01",
}


def test_device_login_flow_polls_and_saves(cli):
    r = cli(
        ["--yes", "--site", "https://x.test", "auth", "login", "--no-browser"],
        ok(GRANT),
        err(400, "authorization_pending"),
        err(400, "slow_down"),
        ok(TOKEN),
        authed=False,
    )
    assert r.exit_code == 0, r.stderr
    assert r.json()["user"] == "a@b.c" and "SECRET" not in r.stdout
    assert [q.url.path for q in r.requests] == ["/huf/api/v1/auth/device/code"] + [
        "/huf/api/v1/auth/device/token"
    ] * 3
    assert "ABCD-1234" in r.stderr
    res = config.resolve()
    assert res.site == "https://x.test" and res.api_key == "SECRET" and res.key_source == "file"
    assert stat.S_IMODE(os.stat(config.config_path()).st_mode) == 0o600


def test_device_login_denied_and_expired(cli):
    assert (
        cli(
            ["--yes", "--site", "https://x.test", "auth", "login"],
            ok(GRANT),
            err(400, "access_denied"),
            authed=False,
        ).exit_code
        == 3
    )
    assert (
        cli(
            ["--yes", "--site", "https://x.test", "auth", "login"],
            ok(GRANT),
            err(400, "expired_token"),
            authed=False,
        ).exit_code
        == 3
    )
    assert config.resolve().api_key is None


def test_login_non_interactive_requires_key(cli):
    r = cli(["--site", "https://x.test", "auth", "login"], ok(GRANT), authed=False)
    assert r.exit_code == 2 and r.requests == []


def test_login_with_api_key_verifies_via_me(cli):
    r = cli(
        ["--site", "https://x.test", "auth", "login", "--api-key", "K2"], ok({"user": "u@x"}), authed=False
    )
    assert r.exit_code == 0 and r.requests[0].url.path.endswith("/me")
    assert config.resolve().api_key == "K2"
    bad = cli(
        ["--site", "https://x.test", "--profile", "p2", "auth", "login", "--api-key", "BAD"],
        err(401, "unauthorized"),
        authed=False,
    )
    assert bad.exit_code == 3 and config.resolve(profile="p2").api_key is None


def test_status_whoami_logout(cli):
    config.store_profile("default", "https://x.test", "K")
    s = cli(["auth", "status"], ok({"user": "u@x"}), authed=False)
    assert s.exit_code == 0 and s.json()["authenticated"] is True and s.json()["identity"]["user"] == "u@x"
    assert "K" != s.json().get("api_key")
    w = cli(["auth", "whoami"], ok({"user": "u@x"}), authed=False)
    assert w.json() == {"user": "u@x"} and w.requests[0].headers["x-huf-api-key"] == "K"
    lo = cli(["--yes", "auth", "logout"], authed=False)
    assert lo.json()["removed"] is True and config.resolve().api_key is None
    assert cli(["auth", "status"], authed=False).exit_code == 3


def test_status_with_revoked_key_exit_3(cli):
    config.store_profile("default", "https://x.test", "K")
    assert cli(["auth", "status"], err(401, "unauthorized"), authed=False).exit_code == 3


def test_env_beats_file_and_flags_beat_env(monkeypatch):
    config.store_profile("default", "https://file.test", "FILEKEY")
    monkeypatch.setenv("HUF_SITE", "https://env.test")
    monkeypatch.setenv("HUF_API_KEY", "ENVKEY")
    r = config.resolve()
    assert (r.site, r.api_key, r.key_source) == ("https://env.test", "ENVKEY", "env")
    assert config.resolve(site="https://flag.test").site == "https://flag.test"


def test_profiles_are_separate_and_quoted():
    config.store_profile("a b", "https://one.test/", "k1")
    config.store_profile("p2", "https://two.test", 'k"2\\')
    assert config.resolve("a b").site == "https://one.test"
    assert config.resolve("p2").api_key == 'k"2\\'
    assert config.remove_profile("p2") and not config.remove_profile("p2")
