"""Shared CLI state, client construction and the error-handling decorator."""

from __future__ import annotations

import functools
import json
import sys
from dataclasses import dataclass

import httpx
import typer
from huf_sdk import Huf, HufError

from . import config
from .output import USAGE, CliExit, Out, exit_code_for


class DryRun(Exception):
    def __init__(self, request: httpx.Request):
        self.request = request


def _dry_transport(request: httpx.Request):
    raise DryRun(request)


@dataclass
class State:
    profile: str | None = None
    site: str | None = None
    json_mode: bool = False
    yes: bool = False
    non_interactive: bool = False
    timeout: float = 60.0
    dry_run: bool = False
    # test seam: a transport (e.g. httpx.MockTransport) used instead of the network
    transport: httpx.BaseTransport | None = None

    @property
    def out(self) -> Out:
        return Out(self.json_mode)

    def resolved(self) -> config.Resolved:
        return config.resolve(self.profile, self.site)

    def client(self, need_key: bool = True) -> Huf:
        r = self.resolved()
        if not r.site:
            raise CliExit(
                3, "No site configured. Run `huf auth login --site URL` or set HUF_SITE.", "no_site"
            )
        if need_key and not r.api_key:
            raise CliExit(3, "Not logged in. Run `huf auth login` or set HUF_API_KEY.", "not_authenticated")
        transport = self.transport
        if self.dry_run:
            transport = httpx.MockTransport(_dry_transport)
        return Huf(
            r.site, r.api_key, timeout=self.timeout, transport=transport, max_retries=0 if self.dry_run else 3
        )

    def confirm(self, prompt: str) -> None:
        if self.yes or self.dry_run:
            return
        if self.non_interactive or not sys.stdin.isatty():
            raise CliExit(USAGE, f"{prompt} Re-run with --yes to confirm.", "confirmation_required")
        if not typer.confirm(prompt):
            raise CliExit(1, "Aborted.", "aborted")


def handle(fn):
    """Wrap a command: turn exceptions into the documented exit codes."""

    @functools.wraps(fn)
    def wrapper(ctx: typer.Context, *a, **kw):
        st: State = ctx.obj
        try:
            return fn(ctx, *a, **kw)
        except DryRun as d:
            _print_dry_run(st, d.request)
            raise typer.Exit(0)
        except typer.Exit:
            raise
        except (CliExit, HufError) as exc:
            st.out.error(exc)
            raise typer.Exit(exit_code_for(exc))
        except httpx.TimeoutException as exc:
            st.out.error(exc)
            raise typer.Exit(7)
        except KeyboardInterrupt:
            raise typer.Exit(130)

    return wrapper


def _print_dry_run(st: State, req: httpx.Request) -> None:
    headers = {
        k: ("***" if k.lower() in ("x-huf-api-key", "authorization") else v) for k, v in req.headers.items()
    }
    body = req.content.decode() if req.content else None
    try:
        body = json.loads(body) if body else None
    except ValueError:
        pass
    st.out.data(
        {"dry_run": True, "method": req.method, "url": str(req.url), "headers": headers, "body": body}
    )
