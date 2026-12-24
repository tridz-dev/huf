"""Device sign-in: the user approves a short code in the browser."""

from __future__ import annotations

import time

from huf_cli import credentials
from huf_cli.api import ApiError, Client

SCOPES = [
	"agents:read",
	"agents:run",
	"conversations:read",
	"conversations:write",
	"runs:read",
	"runs:cancel",
	"brains:connect",
]


class LoginFailed(Exception):
	pass


def device_login(site: str, say=print, sleep=time.sleep) -> dict:
	client = Client(site)
	start = client.post("/auth/device/code", {"client_name": "huf-cli", "scopes": SCOPES})
	say(f"Open {start['verification_uri']} and enter the code {start['user_code']}")
	interval = max(1, int(start.get("interval") or 5))
	deadline = time.monotonic() + int(start.get("expires_in") or 600)
	while time.monotonic() < deadline:
		sleep(interval)
		try:
			token = client.post("/auth/device/token", {"device_code": start["device_code"]})
		except ApiError as exc:
			if exc.code == "slow_down":
				interval += 5
			elif exc.code == "rate_limited":
				sleep(exc.retry_after)
			elif exc.code != "authorization_pending":
				raise LoginFailed(str(exc)) from None
			continue
		credential = {k: token.get(k) for k in ("api_key", "key_id", "user", "scopes", "expires_at")}
		credentials.save(client.site, credential)
		say(f"Signed in to {client.site} as {credential['user']}.")
		return credential
	raise LoginFailed("The code expired before it was approved.")
