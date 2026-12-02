"""auth login|logout|status|whoami. Login uses the v1 device-code flow (RFC 8628)."""

from __future__ import annotations

import time
import webbrowser

import httpx
import typer
from huf_sdk import Huf, HufApiError
from huf_sdk._core import PREFIX, parse_error, unwrap

from .. import config
from ..core import handle
from ..output import AUTH, TIMEOUT, USAGE, CliExit, dump

app = typer.Typer(no_args_is_help=True)
POLL_SLEEP = time.sleep


def _post(http: httpx.Client, path: str, body: dict) -> dict:
    resp = http.post(f"{PREFIX}{path}", json=body)
    if resp.status_code >= 400:
        raise parse_error(resp.status_code, resp)
    return unwrap(resp)


def device_login(st, site: str, scopes: list[str] | None, open_browser: bool) -> dict:
    with httpx.Client(base_url=site, timeout=st.timeout, transport=st.transport) as http:
        body = {"client_name": "huf-cli", **({"scopes": scopes} if scopes else {})}
        grant = _post(http, "/auth/device/code", body)
        uri = grant.get("verification_uri_complete") or grant["verification_uri"]
        st.out.info(f"Open {grant['verification_uri']} and enter code {grant['user_code']}")
        if open_browser:
            try:
                webbrowser.open(uri)
            except Exception:
                pass
        interval = float(grant.get("interval") or 5)
        deadline = time.monotonic() + min(float(grant.get("expires_in") or 600), max(st.timeout, 1) * 100)
        while True:
            POLL_SLEEP(interval)
            try:
                return _post(http, "/auth/device/token", {"device_code": grant["device_code"]})
            except HufApiError as exc:
                if exc.code == "authorization_pending":
                    pass
                elif exc.code == "slow_down":
                    interval += 5
                elif exc.code == "access_denied":
                    raise CliExit(AUTH, "Login was denied in the browser.", "access_denied")
                elif exc.code in ("expired_token", "invalid_grant"):
                    raise CliExit(AUTH, "The login request expired. Run `huf auth login` again.", exc.code)
                else:
                    raise
            if time.monotonic() >= deadline:
                raise CliExit(TIMEOUT, "Timed out waiting for browser approval.", "timeout")


@app.command("login")
@handle
def login(
    ctx: typer.Context,
    api_key: str = typer.Option(
        None, "--api-key", envvar="HUF_API_KEY", help="Use an existing key instead of the browser flow."
    ),
    scope: list[str] = typer.Option(None, "--scope", help="Scope to request (repeatable)."),
    no_browser: bool = typer.Option(False, "--no-browser"),
):
    st = ctx.obj
    site = st.resolved().site
    if not site:
        raise CliExit(USAGE, "--site (or HUF_SITE) is required to log in.", "usage")
    name = st.resolved().profile
    if st.dry_run:
        st.out.data(
            {"dry_run": True, "method": "POST", "url": f"{site.rstrip('/')}{PREFIX}/auth/device/code"}
        )
        return
    if api_key:
        who = dump(Huf(site, api_key, timeout=st.timeout, transport=st.transport, max_retries=0).me())
        key = api_key
    else:
        if st.non_interactive and not st.yes:
            raise CliExit(
                USAGE,
                "Browser login needs a person; pass --api-key / HUF_API_KEY for non-interactive use.",
                "usage",
            )
        grant = device_login(st, site, scope or None, not no_browser)
        key = grant["api_key"]
        who = {
            "user": grant.get("user"),
            "scopes": grant.get("scopes"),
            "expires_at": grant.get("expires_at"),
        }
    where = config.store_profile(name, site, key)
    st.out.data(
        {"profile": name, "site": site, "stored_in": where, **who},
        f"Logged in to {site} as profile '{name}' (key in {where}).",
    )


@app.command("logout")
@handle
def logout(ctx: typer.Context):
    st = ctx.obj
    name = st.resolved().profile
    st.confirm(f"Remove saved credentials for profile '{name}'?")
    removed = config.remove_profile(name)
    st.out.data(
        {"profile": name, "removed": removed},
        f"Logged out of '{name}'." if removed else f"No saved profile '{name}'.",
    )


@app.command("status")
@handle
def status(ctx: typer.Context):
    st = ctx.obj
    r = st.resolved()
    info = {
        "profile": r.profile,
        "site": r.site,
        "authenticated": bool(r.api_key),
        "key_source": r.key_source,
    }
    if r.site and r.api_key and not st.dry_run:
        try:
            info["identity"] = dump(st.client().me())
        except HufApiError as exc:
            info["authenticated"] = False
            info["error"] = exc.message
    st.out.data(info, "\n".join(f"{k}: {v}" for k, v in info.items()))
    if not info["authenticated"]:
        raise typer.Exit(AUTH)


@app.command("whoami")
@handle
def whoami(ctx: typer.Context):
    st = ctx.obj
    me = dump(st.client().me())
    st.out.data(me, "\n".join(f"{k}: {v}" for k, v in me.items()))
