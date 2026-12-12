"""Local fixtures for the Decision regression suite: no network, no real site."""

from __future__ import annotations

import socket

import pytest


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
	def _fail(*args, **kwargs):
		raise AssertionError("regression tests must not open network connections")

	monkeypatch.setattr(socket, "create_connection", _fail)
	monkeypatch.setattr(socket, "getaddrinfo", _fail)
