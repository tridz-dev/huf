import json

import pytest
from huf_cli import credentials
from huf_cli.api import ApiError, Client, NetworkError, normalize_site
from huf_cli.login import device_login
from huf_cli.main import main


@pytest.mark.parametrize(
	("value", "expected"),
	[
		("huf.example.com", "https://huf.example.com"),
		("https://Huf.Example.com/desk", "https://huf.example.com"),
		("http://localhost:8000", "http://localhost:8000"),
		("http://bench.localhost:8001/", "http://bench.localhost:8001"),
		("http://[::1]:8000", "http://[::1]:8000"),
	],
)
def test_site_addresses(value, expected):
	assert normalize_site(value) == expected


@pytest.mark.parametrize(
	"value", ["http://huf.example.com", "http://localhost.example.com", "ftp://x", "https://u:p@x.com", ""]
)
def test_unsafe_site_addresses_are_refused(value):
	with pytest.raises(ValueError):
		normalize_site(value)


def test_bench_site_name_goes_to_this_computer(site):
	port = site.url.rsplit(":", 1)[1]
	Client(f"http://my-bench.localhost:{port}", "k").post("/brains/disconnect")
	assert site.requests[0][2]["Host"] == f"my-bench.localhost:{port}"


def test_the_key_does_not_follow_a_redirect(site):
	with pytest.raises(ApiError):
		Client(site.url, "k").get("/redirect")
	assert "/stolen" not in site.paths()


def test_unreachable_site_is_a_clear_error():
	with pytest.raises(NetworkError):
		Client("http://127.0.0.1:9", "k").get("/brains")


def test_device_login_saves_a_private_credential(site, home):
	said = []
	device_login(site.url, say=said.append, sleep=lambda _s: None)
	assert "AAAA-BBBB" in said[0]
	assert "huf_sk_secret" not in " ".join(said)
	assert "brains:connect" in site.requests[0][1]["scopes"]
	path = credentials.config_path()
	assert path == home / ".config" / "huf" / "credentials.json"
	assert path.stat().st_mode & 0o777 == 0o600
	assert path.parent.stat().st_mode & 0o777 == 0o700
	assert json.loads(path.read_text())["sites"][site.url]["api_key"] == "huf_sk_secret"


def test_credentials_are_kept_per_site_and_can_be_forgotten(home):
	credentials.save("https://a.example.com", {"api_key": "a"})
	credentials.save("https://b.example.com", {"api_key": "b"})
	assert credentials.forget("https://a.example.com")
	assert credentials.load_all() == {"https://b.example.com": {"api_key": "b"}}


def test_commands_without_a_sign_in_fail_cleanly(home, capsys):
	assert main(["run", "Agent", "--message", "hi", "--site", "https://a.example.com"]) == 1
	assert "Not signed in" in capsys.readouterr().err
