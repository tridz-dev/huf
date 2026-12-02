"""Declarative `apply` / `diff` against /config/apply and /config/plan."""

from __future__ import annotations

import sys
from pathlib import Path

import typer

from ..core import handle
from ..output import USAGE, VALIDATION, CliExit, dump


def _read(path: str) -> str:
    try:
        text = sys.stdin.read() if path == "-" else Path(path).read_text()
    except OSError as exc:
        raise CliExit(USAGE, f"Cannot read {path}: {exc}", "usage")
    if not text.strip():
        raise CliExit(USAGE, f"{path} is empty.", "usage")
    return text


def _pretty(res: dict) -> str:
    lines = [
        f"{i.get('kind', '')}/{i.get('name', '')}  {i.get('status') or i.get('action')}"
        for i in res.get("items", [])
    ]
    summary = res.get("summary")
    if summary:
        lines.append(", ".join(f"{k}={v}" for k, v in summary.items()))
    return "\n".join(lines) or "(no changes)"


def _emit(st, res: dict) -> None:
    st.out.data(res, _pretty(res))
    if res.get("ok") is False:
        raise typer.Exit(VALIDATION)


def register(root: typer.Typer) -> None:
    @root.command("apply", help="Apply a YAML/JSON manifest (idempotent). Use --dry-run to only plan.")
    @handle
    def apply(
        ctx: typer.Context,
        file: str = typer.Option(..., "-f", "--file", help="Manifest path, or - for stdin."),
        dry_run: bool = typer.Option(False, "--dry-run", help="Server-side plan only; change nothing."),
        atomic: bool = typer.Option(None, "--atomic/--no-atomic", help="All-or-nothing apply."),
    ):
        st = ctx.obj
        text = _read(file)
        c = st.client()
        if dry_run:
            res = dump(c.config.plan(yaml=text))
        else:
            res = dump(c.config.apply(yaml=text, atomic=atomic))
        _emit(st, res)

    @root.command("diff", help="Show what `apply` would change.")
    @handle
    def diff(
        ctx: typer.Context,
        file: str = typer.Option(..., "-f", "--file", help="Manifest path, or - for stdin."),
    ):
        st = ctx.obj
        _emit(st, dump(st.client().config.plan(yaml=_read(file))))
