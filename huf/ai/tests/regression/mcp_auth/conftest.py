import pytest

from huf.ai.tests.regression.mcp_auth._fakes import Env


@pytest.fixture
def env(monkeypatch):
    return Env(monkeypatch)
