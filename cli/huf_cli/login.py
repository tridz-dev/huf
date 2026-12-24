"""Device sign-in: the user approves a short code in the browser."""

from __future__ import annotations

import time

from huf_cli import credentials, retry
from huf_cli.api import ApiError, Client, NetworkError
from huf_cli.terminal import clean_line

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


class SignInNeeded(Exception):
	"""There is no saved sign-in, and nobody is there to approve a new one."""


def device_login(site: str, say=print, sleep=time.sleep, on_retry=None) -> dict:
	"""Sign in and save the credential. Waits for a site that cannot be reached yet."""

	def tell(error, delay):
		say(f"{error} Trying again in {delay:.0f} s.")

	client = Client(site)
	request = {"client_name": "huf-cli", "scopes": SCOPES}
	start = retry.first_connect(lambda: client.post("/auth/device/code", request), on_retry or tell, sleep)
	say(f"Open {clean_line(start['verification_uri'])} and enter the code {clean_line(start['user_code'])}")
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
			elif exc.code != "authorization_pending" and not retry.is_transient(exc):
				raise LoginFailed(str(exc)) from None
			continue
		except NetworkError:
			continue  # the code stays valid until its deadline
		credential = {k: token.get(k) for k in ("api_key", "key_id", "user", "scopes", "expires_at")}
		credentials.save(client.site, credential)
		say(f"Signed in to {client.site} as {clean_line(credential['user'])}.")
		return credential
	raise LoginFailed("The code expired before it was approved.")
