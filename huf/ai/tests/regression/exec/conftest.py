"""Shared fixtures for the SSH / Docker / code-exec regression suite (no network, no LLM, no real ssh/docker)."""

import socket

import pytest


def _blocked(*_args, **_kwargs):
	raise AssertionError("regression suite: real network access attempted")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
	"""Fail loudly on any outbound connection or DNS lookup from the test process."""
	monkeypatch.setattr(socket, "create_connection", _blocked)
	monkeypatch.setattr(socket, "getaddrinfo", _blocked)
	monkeypatch.setattr(socket, "gethostbyname", _blocked)
	return True
