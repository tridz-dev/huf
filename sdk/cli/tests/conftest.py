import httpx
import pytest
from helpers import Result, ok
from typer.testing import CliRunner

from huf_cli.core import State
from huf_cli.main import app


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    for k in ("HUF_SITE", "HUF_API_KEY", "HUF_PROFILE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HUF_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setenv("HUF_NO_KEYRING", "1")
    monkeypatch.setattr("huf_cli.commands.run.POLL_INTERVAL", 0)
    monkeypatch.setattr("huf_cli.commands.auth.POLL_SLEEP", lambda s: None)


@pytest.fixture
def cli(monkeypatch):
    """invoke(args, *responses): responses are served in order (last one repeats)."""

    def invoke(args, *responses, authed=True, input=None):
        if authed:
            monkeypatch.setenv("HUF_SITE", "https://x.test")
            monkeypatch.setenv("HUF_API_KEY", "KEY")
        reqs, queue = [], list(responses)

        def handler(request):
            reqs.append(request)
            r = queue.pop(0) if len(queue) > 1 else (queue[0] if queue else ok({}))
            return r(request) if callable(r) else r

        st = State(transport=httpx.MockTransport(handler))
        res = CliRunner().invoke(app, ["--json", *args], obj=st, input=input)
        return Result(res, reqs)

    return invoke
