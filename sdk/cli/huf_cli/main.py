"""`huf` entry point: global flags, client construction, uniform error handling."""

from __future__ import annotations

import sys

import typer

from ._version import __version__
from .core import State

app = typer.Typer(
    name="huf", help="Command line for the Huf API v1.", no_args_is_help=True, add_completion=True
)


def _version(value: bool) -> None:
    if value:
        print(__version__)
        raise typer.Exit(0)


@app.callback()
def _root(
    ctx: typer.Context,
    profile: str = typer.Option(None, "--profile", help="Saved profile name."),
    site: str = typer.Option(None, "--site", help="Site URL (overrides profile / HUF_SITE)."),
    json_out: bool = typer.Option(
        None, "--json/--no-json", help="JSON output (default when stdout is not a TTY)."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Assume yes for confirmations."),
    non_interactive: bool = typer.Option(False, "--non-interactive", help="Never prompt."),
    timeout: float = typer.Option(60.0, "--timeout", help="Request / wait timeout in seconds."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Print the request instead of sending it."),
    version: bool = typer.Option(False, "--version", help="Show version.", is_eager=True, callback=_version),
):
    if json_out is None:
        json_out = not sys.stdout.isatty()
    prev = ctx.obj if isinstance(ctx.obj, State) else None  # tests pre-seed the transport
    ctx.obj = State(
        profile,
        site,
        json_out,
        yes,
        non_interactive or not sys.stdin.isatty(),
        timeout,
        dry_run,
        prev.transport if prev else None,
    )


def _register() -> None:
    from .commands import (
        agents,
        apply,
        approvals,
        auth,
        catalogue,
        conversations,
        knowledge,
        monitoring,
        run,
        runs,
    )

    app.add_typer(auth.app, name="auth", help="Log in, log out, show identity.")
    app.add_typer(agents.app, name="agents", help="List and inspect agents.")
    app.add_typer(conversations.app, name="conversations", help="Conversations and messages.")
    app.add_typer(runs.app, name="runs", help="Inspect runs and their events.")
    app.add_typer(knowledge.app, name="knowledge", help="Knowledge sources, imports and search.")
    app.add_typer(approvals.app, name="approvals", help="List and decide pending approvals.")
    app.add_typer(monitoring.app, name="monitoring", help="Health and recent failures.")
    catalogue.register(app)
    apply.register(app)
    run.register(app)


_register()


def main() -> None:
    app()


if __name__ == "__main__":
    main()
