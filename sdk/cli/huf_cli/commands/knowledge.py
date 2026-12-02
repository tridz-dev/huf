"""Knowledge sources, imports and search."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from ..core import handle
from ..output import USAGE, CliExit, dump, table

app = typer.Typer(no_args_is_help=True)


def _json_arg(value: str) -> dict:
    """`--config` accepts inline JSON or @path/to/file.json."""
    try:
        text = Path(value[1:]).read_text() if value.startswith("@") else value
        data = json.loads(text)
    except (OSError, ValueError) as exc:
        raise CliExit(USAGE, f"Invalid --config: {exc}", "usage")
    if not isinstance(data, dict):
        raise CliExit(USAGE, "--config must be a JSON object.", "usage")
    return data


@app.command("sources", help="List knowledge sources.")
@handle
def sources(
    ctx: typer.Context,
    limit: int = typer.Option(None, "--limit"),
    offset: int = typer.Option(None, "--offset"),
):
    st = ctx.obj
    res = dump(st.client().knowledge.list(limit=limit, offset=offset))
    st.out.data(res, table(res.get("items", []), ["id", "source_name", "knowledge_type", "status"]))


@app.command("get", help="Show one knowledge source.")
@handle
def get(ctx: typer.Context, source_id: str):
    st = ctx.obj
    st.out.data(dump(st.client().knowledge.get(source_id)))


@app.command("create", help="Create a knowledge source.")
@handle
def create(
    ctx: typer.Context,
    name: str,
    description: str = typer.Option(None, "--description"),
    type_: str = typer.Option(None, "--type"),
    scope: str = typer.Option(None, "--scope"),
):
    st = ctx.obj
    st.out.data(
        dump(st.client().knowledge.create(name, description=description, knowledge_type=type_, scope=scope))
    )


@app.command("import", help="Start an import into a source.")
@handle
def import_(
    ctx: typer.Context,
    source_id: str,
    kind: str = typer.Option(..., "--kind", help="Import kind, e.g. url, text, file."),
    config: str = typer.Option("{}", "--config", help="JSON object or @file.json."),
):
    st = ctx.obj
    cfg = _json_arg(config)
    st.out.data(dump(st.client().knowledge.start_import(source_id, kind, cfg)))


@app.command("status", help="Show an import's status.")
@handle
def status(
    ctx: typer.Context,
    import_id: str,
    items: bool = typer.Option(False, "--items", help="Include per-item results."),
    limit: int = typer.Option(None, "--limit"),
    offset: int = typer.Option(None, "--offset"),
):
    st = ctx.obj
    res = dump(
        st.client().knowledge.get_import(
            import_id, include_items=True if items else None, limit=limit, offset=offset
        )
    )
    st.out.data(res, f"{res.get('id')}  {res.get('status')}")


@app.command("cancel", help="Cancel an import.")
@handle
def cancel(ctx: typer.Context, import_id: str):
    st = ctx.obj
    st.out.data(dump(st.client().knowledge.cancel_import(import_id)))


@app.command("search", help="Search a knowledge source.")
@handle
def search(ctx: typer.Context, source_id: str, query: str, top_k: int = typer.Option(None, "--top-k")):
    st = ctx.obj
    st.out.data(dump(st.client().knowledge.search(source_id, query, top_k=top_k)))
