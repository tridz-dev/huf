"""Catalogue, knowledge, config, monitoring, device-login and approval resources.

Each operation is described once as a `(method, path, kwargs, model)` spec; the
sync and async classes only differ in whether the transport call is awaited.
"""

from __future__ import annotations

from typing import Any

from . import models as m
from ._core import seg, to_model

Spec = tuple  # (http method, path, request kwargs, model class)


def _page(**kw: Any) -> dict:
    return {"params": kw}


def _list(path: str, model: type, **filters: Any) -> Spec:
    return ("GET", path, _page(**filters), model)


def _get(path: str, ident: str, model: type) -> Spec:
    return ("GET", f"{path}/{seg(ident)}", {}, model)


class _Sync:
    def __init__(self, c): self._c = c

    def _run(self, spec: Spec):
        method, path, kw, model = spec
        return to_model(model, self._c._request(method, path, **kw))


class _Async:
    def __init__(self, c): self._c = c

    async def _run(self, spec: Spec):
        method, path, kw, model = spec
        return to_model(model, await self._c._request(method, path, **kw))


class _Specs:
    """Operation specs shared by the sync and async flavours."""

    # -- catalogue (read-only) -------------------------------------------------
    @staticmethod
    def flows_list(limit=None, offset=None, q=None, status=None, category=None):
        return _list("/flows", m.FlowList, limit=limit, offset=offset, q=q, status=status, category=category)

    @staticmethod
    def flows_get(i): return _get("/flows", i, m.Flow)

    @staticmethod
    def gateways_list(limit=None, offset=None, q=None, provider=None, is_enabled=None):
        return _list("/gateways", m.GatewayList, limit=limit, offset=offset, q=q, provider=provider,
                     is_enabled=is_enabled)

    @staticmethod
    def gateways_get(i): return _get("/gateways", i, m.Gateway)

    @staticmethod
    def mcp_list(limit=None, offset=None, q=None, enabled=None, transport_type=None):
        return _list("/mcp-servers", m.McpServerList, limit=limit, offset=offset, q=q, enabled=enabled,
                     transport_type=transport_type)

    @staticmethod
    def mcp_get(i): return _get("/mcp-servers", i, m.McpServer)

    @staticmethod
    def procedures_list(limit=None, offset=None, q=None, status=None, tier=None, approval_status=None):
        return _list("/procedures", m.ProcedureList, limit=limit, offset=offset, q=q, status=status, tier=tier,
                     approval_status=approval_status)

    @staticmethod
    def procedures_get(i): return _get("/procedures", i, m.Procedure)

    @staticmethod
    def providers_list(limit=None, offset=None, q=None, provider_brand=None):
        return _list("/providers", m.ProviderList, limit=limit, offset=offset, q=q, provider_brand=provider_brand)

    @staticmethod
    def providers_get(i): return _get("/providers", i, m.Provider)

    @staticmethod
    def skills_list(limit=None, offset=None, q=None, status=None, skill_category=None, source_type=None):
        return _list("/skills", m.SkillList, limit=limit, offset=offset, q=q, status=status,
                     skill_category=skill_category, source_type=source_type)

    @staticmethod
    def skills_get(i): return _get("/skills", i, m.Skill)

    @staticmethod
    def tools_list(limit=None, offset=None, q=None, types=None, tool_type=None):
        return _list("/tools", m.ToolList, limit=limit, offset=offset, q=q, types=types, tool_type=tool_type)

    @staticmethod
    def tools_get(i): return _get("/tools", i, m.Tool)

    # -- knowledge -------------------------------------------------------------
    @staticmethod
    def kn_list(limit=None, offset=None): return _list("/knowledge/sources", m.KnowledgeSourceList, limit=limit, offset=offset)

    @staticmethod
    def kn_get(i): return _get("/knowledge/sources", i, m.KnowledgeSource)

    @staticmethod
    def kn_create(source_name, description=None, knowledge_type=None, scope=None):
        body = {k: v for k, v in {"source_name": source_name, "description": description,
                                  "knowledge_type": knowledge_type, "scope": scope}.items() if v is not None}
        return ("POST", "/knowledge/sources", {"json": body}, m.KnowledgeSource)

    @staticmethod
    def kn_import(source_id, source_kind, config):
        return ("POST", f"/knowledge/sources/{seg(source_id)}/imports",
                {"json": {"source_kind": source_kind, "config": config}}, m.KnowledgeImport)

    @staticmethod
    def kn_search(source_id, query, top_k=None):
        body = {"query": query, **({"top_k": top_k} if top_k is not None else {})}
        return ("POST", f"/knowledge/sources/{seg(source_id)}/search", {"json": body}, m.KnowledgeSearchResult)

    @staticmethod
    def kn_import_get(import_id, include_items=None, limit=None, offset=None):
        return ("GET", f"/knowledge/imports/{seg(import_id)}",
                _page(include_items=include_items, limit=limit, offset=offset), m.KnowledgeImport)

    @staticmethod
    def kn_import_cancel(import_id):
        return ("POST", f"/knowledge/imports/{seg(import_id)}/cancel", {}, m.KnowledgeImport)

    # -- config ----------------------------------------------------------------
    @staticmethod
    def cfg(action, manifest=None, manifests=None, yaml=None, atomic=None, dry_run=None):
        body = {k: v for k, v in {"manifest": manifest, "manifests": manifests, "yaml": yaml, "atomic": atomic,
                                  "dry_run": dry_run}.items() if v is not None}
        model = m.ConfigPlan if action == "plan" else m.ConfigApplyResult
        return ("POST", f"/config/{action}", {"json": body}, model)

    # -- monitoring ------------------------------------------------------------
    @staticmethod
    def mon_health(window_hours=None):
        return _list("/monitoring/health", m.MonitoringHealth, window_hours=window_hours)

    @staticmethod
    def mon_failed(limit=None, offset=None, window_hours=None, agent_id=None):
        return _list("/monitoring/failed-runs", m.FailedRunList, limit=limit, offset=offset,
                     window_hours=window_hours, agent_id=agent_id)

    # -- device login ----------------------------------------------------------
    @staticmethod
    def dev_code(client_name=None, scopes=None):
        body = {k: v for k, v in {"client_name": client_name, "scopes": scopes}.items() if v is not None}
        return ("POST", "/auth/device/code", {"json": body}, m.DeviceCode)

    @staticmethod
    def dev_token(device_code):
        return ("POST", "/auth/device/token", {"json": {"device_code": device_code}}, m.DeviceToken)

    @staticmethod
    def dev_lookup(user_code): return _list("/auth/device/lookup", m.DeviceLogin, user_code=user_code)

    @staticmethod
    def dev_approve(user_code, decision=None, scopes=None, label=None, expires_in_days=None):
        body = {k: v for k, v in {"user_code": user_code, "decision": decision, "scopes": scopes, "label": label,
                                  "expires_in_days": expires_in_days}.items() if v is not None}
        return ("POST", "/auth/device/approve", {"json": body}, m.DeviceApproval)

    # -- approvals -------------------------------------------------------------
    @staticmethod
    def appr_list(source=None, limit=None): return _list("/approvals", m.ApprovalList, source=source, limit=limit)

    @staticmethod
    def appr_decide(approval_id, decision, comment=None):
        body = {"decision": decision, **({"comment": comment} if comment is not None else {})}
        return ("POST", f"/approvals/{seg(approval_id)}/decision", {"json": body}, m.ApprovalDecision)


S = _Specs


def _make(base: type, prefix: str, is_async: bool, methods: dict[str, str]) -> type:
    """Build a resource class whose methods forward to `_Specs.<spec>`."""
    ns: dict[str, Any] = {}
    for name, spec_name in methods.items():
        spec = getattr(S, spec_name)
        def fn(self, *a, _spec=spec, **kw):
            return self._run(_spec(*a, **kw))  # coroutine for the async flavour
        fn.__name__ = name
        ns[name] = fn
    return type(prefix, (base,), ns)


_CATALOGUE = {
    "Flows": {"list": "flows_list", "get": "flows_get"},
    "Gateways": {"list": "gateways_list", "get": "gateways_get"},
    "McpServers": {"list": "mcp_list", "get": "mcp_get"},
    "Procedures": {"list": "procedures_list", "get": "procedures_get"},
    "Providers": {"list": "providers_list", "get": "providers_get"},
    "Skills": {"list": "skills_list", "get": "skills_get"},
    "Tools": {"list": "tools_list", "get": "tools_get"},
    "Knowledge": {"list": "kn_list", "get": "kn_get", "create": "kn_create", "start_import": "kn_import",
                  "search": "kn_search", "get_import": "kn_import_get", "cancel_import": "kn_import_cancel"},
    "Monitoring": {"health": "mon_health", "failed_runs": "mon_failed"},
    "DeviceAuth": {"code": "dev_code", "token": "dev_token", "lookup": "dev_lookup", "approve": "dev_approve"},
    "Approvals": {"list": "appr_list", "decide": "appr_decide"},
}

for _name, _methods in _CATALOGUE.items():
    globals()[_name] = _make(_Sync, _name, False, _methods)
    globals()[f"Async{_name}"] = _make(_Async, f"Async{_name}", True, _methods)


class Config(_Sync):
    def plan(self, **kw): return self._run(S.cfg("plan", **kw))
    def apply(self, **kw): return self._run(S.cfg("apply", **kw))


class AsyncConfig(_Async):
    def plan(self, **kw): return self._run(S.cfg("plan", **kw))
    def apply(self, **kw): return self._run(S.cfg("apply", **kw))


NAMESPACES = {
    "flows": "Flows", "gateways": "Gateways", "mcp_servers": "McpServers", "procedures": "Procedures",
    "providers": "Providers", "skills": "Skills", "tools": "Tools", "knowledge": "Knowledge",
    "monitoring": "Monitoring", "device_auth": "DeviceAuth", "config": "Config",
    "approvals": "Approvals",
}


def attach(client, is_async: bool) -> None:
    for attr, cls_name in NAMESPACES.items():
        cls = globals()[("Async" if is_async else "") + cls_name]
        setattr(client, attr, cls(client))
