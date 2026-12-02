"""Read-only catalogue groups: tools, skills, mcp, flows, procedures, providers, gateways."""

from __future__ import annotations

import typer

from ..core import handle
from ..output import dump, table

# group -> (SDK namespace, help, extra list filters (option name -> SDK kwarg), table columns)
GROUPS: dict[str, tuple[str, str, dict[str, str], list[str]]] = {
    "tools": ("tools", "Tools available to agents.", {"tool-type": "tool_type"}, ["id", "name", "tool_type"]),
    "skills": (
        "skills",
        "Agent skills.",
        {"status": "status", "category": "skill_category"},
        ["id", "name", "status"],
    ),
    "mcp": (
        "mcp_servers",
        "MCP servers (client side).",
        {"transport": "transport_type"},
        ["id", "name", "transport_type"],
    ),
    "flows": ("flows", "Flows.", {"status": "status", "category": "category"}, ["id", "name", "status"]),
    "procedures": (
        "procedures",
        "Procedures.",
        {"status": "status", "tier": "tier"},
        ["id", "name", "status"],
    ),
    "providers": (
        "providers",
        "AI providers.",
        {"brand": "provider_brand"},
        ["id", "name", "provider_brand"],
    ),
    "gateways": (
        "gateways",
        "Messaging gateways (read-only).",
        {"provider": "provider"},
        ["id", "name", "provider"],
    ),
}


def _build(name: str, ns: str, help_: str, filters: dict[str, str], cols: list[str]) -> typer.Typer:
    app = typer.Typer(no_args_is_help=True, help=help_)

    @app.command("list")
    @handle
    def list_(
        ctx: typer.Context,
        limit: int = typer.Option(None, "--limit"),
        offset: int = typer.Option(None, "--offset"),
        q: str = typer.Option(None, "--q", help="Search text."),
        filter_: list[str] = typer.Option(
            [], "--filter", "-F", help=f"KEY=VALUE filter; keys: {', '.join(filters) or 'none'}."
        ),
    ):
        st = ctx.obj
        kw: dict = {"limit": limit, "offset": offset, "q": q}
        for item in filter_:
            key, sep, val = item.partition("=")
            if not sep or key not in filters:
                from ..output import USAGE, CliExit

                raise CliExit(USAGE, f"Unknown filter {item!r}; allowed keys: {', '.join(filters)}.", "usage")
            kw[filters[key]] = val
        res = dump(getattr(st.client(), ns).list(**kw))
        st.out.data(res, table(res.get("items", []), cols))

    @app.command("get")
    @handle
    def get(ctx: typer.Context, item_id: str = typer.Argument(..., metavar="ID")):
        st = ctx.obj
        st.out.data(dump(getattr(st.client(), ns).get(item_id)))

    return app


def register(root: typer.Typer) -> None:
    for name, (ns, help_, filters, cols) in GROUPS.items():
        root.add_typer(_build(name, ns, help_, filters, cols), name=name, help=help_)
