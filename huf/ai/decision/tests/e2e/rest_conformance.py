#!/usr/bin/env python3
"""REST v1 decisions conformance and gap-reproduction script (read-mostly).

Usage (stdlib only; jsonschema and openapi-spec-validator are used when importable):

    HUF_BASE_URL=http://127.0.0.1:8190 HUF_HOST=drint1.localhost \
    HUF_KEY_ALL=... python3 rest_conformance.py [--json out.json] [--strict]

Environment
  HUF_BASE_URL            required, e.g. http://127.0.0.1:8190
  HUF_HOST                optional Host header (bench virtual host)
  HUF_KEY_ALL             required. Key with all four decisions:* scopes, owner holds decision.admin
  HUF_KEY_ONLY_READ / _RUN / _EVALUATE / _ADMIN   keys holding exactly one scope (optional)
  HUF_KEY_NODEC           key without any decisions:* scope (optional)
  HUF_KEY_NOCAP           all scopes, owner lacks the decision.* capabilities (optional)
  HUF_KEY_REVOKED / HUF_KEY_EXPIRED               revoked / expired keys (optional)
  HUF_POLICY              exposed, enabled policy (default qa-urgency)
  HUF_POLICY_NO_API       enabled policy with allow_api_access=0 (default test_policy)
  HUF_POLICY_DISABLED     policy with enabled=0 (default "Issue Priority")
  HUF_DEPLOYMENT          deployment name for admin pin / ad-hoc tests (default qa-fake-huflocaldecision)
  HUF_SCHEMA_DIR          dir with huf/api/v1/schemas/decision/*.json (optional)
  HUF_SPEC_SNAPSHOT       path to huf/api/v1/tests/openapi_snapshot.json (optional)
  HUF_EXPECT_KILL_SWITCH  set to "off" when the operator has switched Agent Settings.decision_runtime_enabled
                          off; enables the kill-switch assertions (and skips the happy path)
  HUF_EVICT_CMD           shell command that deletes the idempotency cache entry named by env IDEM_CACHE_KEY
                          (needed to reproduce gap 2). Example for a bench:
                          cd ~/frappe/benches/drint1 && bench --site drint1.localhost execute \
                              frappe.cache.delete_value --args "[\"$IDEM_CACHE_KEY\"]"
  HUF_KEY_ALL_ID         name (id) of the HUF_KEY_ALL key; needed with HUF_EVICT_CMD, since the idempotency
                          namespace is user + credential id + key
  HUF_TAG                 metadata.origin_ref prefix stamped on every call this script creates (default m6)

Every run request carries metadata.origin_ref starting with HUF_TAG, so test calls are identifiable.
Keys are never printed. Result statuses:
  PASS      behaviour matches the contract
  FAIL      deviates from the contract (a bug)
  GAP       a known gap (FINAL-REVIEW gaps 2-4): the assertion states the DESIRED behaviour and currently fails
  SKIP      prerequisite (key, hook, state) missing
  INFO      observation recorded without a pass/fail verdict
Exit code is 1 when any FAIL exists; with --strict, GAP also counts. After the gaps are fixed the GAP
rows should flip to PASS and --strict becomes the regression gate.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = os.environ.get("HUF_BASE_URL", "").rstrip("/")
HOST = os.environ.get("HUF_HOST")
API = "/huf/api/v1"
TAG = os.environ.get("HUF_TAG", "m6")
POLICY = os.environ.get("HUF_POLICY", "qa-urgency")
POLICY_NO_API = os.environ.get("HUF_POLICY_NO_API", "test_policy")
POLICY_DISABLED = os.environ.get("HUF_POLICY_DISABLED", "Issue Priority")
DEPLOYMENT = os.environ.get("HUF_DEPLOYMENT", "qa-fake-huflocaldecision")
KILL_OFF = os.environ.get("HUF_EXPECT_KILL_SWITCH", "").lower() == "off"
KEYS = {n: os.environ.get(f"HUF_KEY_{n}") for n in
        ("ALL", "ONLY_READ", "ONLY_RUN", "ONLY_EVALUATE", "ONLY_ADMIN", "NODEC", "NOCAP", "REVOKED", "EXPIRED")}
RESULTS: list[dict] = []
RUN_BODY = {"policy": POLICY, "state": {"request": "checkout page is down for every customer"}}


# --------------------------------------------------------------------------- http


class Resp:
    def __init__(self, status, headers, raw):
        self.status, self.headers, self.raw = status, headers, raw
        try:
            self.json = json.loads(raw) if raw else None
        except ValueError:
            self.json = None

    @property
    def err(self):
        j = self.json
        return j.get("error") if isinstance(j, dict) and isinstance(j.get("error"), dict) else None

    @property
    def code(self):
        return (self.err or {}).get("code")

    @property
    def data(self):
        return self.json.get("data") if isinstance(self.json, dict) else None


def call(method, path, key=None, body=None, raw_body=None, headers=None, query=None, ctype="application/json"):
    url = BASE + path + (("?" + query) if query else "")
    hdrs = {"Accept": "application/json"}
    if HOST:
        hdrs["Host"] = HOST
    if key:
        hdrs["X-Huf-Api-Key"] = key
    data = raw_body
    if body is not None:
        data = json.dumps(body).encode()
    if data is not None:
        hdrs["Content-Type"] = ctype
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return Resp(r.status, dict(r.headers), r.read())
    except urllib.error.HTTPError as e:
        return Resp(e.code, dict(e.headers), e.read())
    except Exception as e:  # connection reset on huge bodies etc.
        return Resp(0, {}, repr(e).encode())


def call_large(path, key, raw, ctype="application/json"):
    """POST a large body over a raw socket, reading the response while sending.

    A server that answers 413 before it has read the whole body closes the connection with data
    still unread; the TCP reset can discard the response if the client only reads after sending.
    """
    import select
    import socket
    from urllib.parse import urlsplit
    parts = urlsplit(BASE)
    head = [f"POST {path} HTTP/1.1", f"Host: {HOST or parts.netloc}", "Accept: application/json",
            f"Content-Type: {ctype}", f"Content-Length: {len(raw)}", "Connection: close"]
    if key:
        head.append(f"X-Huf-Api-Key: {key}")
    payload = ("\r\n".join(head) + "\r\n\r\n").encode()
    received = b""
    try:
        sock = socket.create_connection((parts.hostname, parts.port or 80), timeout=90)
        sock.sendall(payload)
        view, sent = memoryview(raw), 0
        while sent < len(raw):
            readable, _, _ = select.select([sock], [], [], 0)
            if readable:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                received += chunk
                break
            try:
                sent += sock.send(view[sent:sent + 65536])
            except OSError:
                break
        sock.settimeout(10)
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                received += chunk
        except OSError:
            pass
        sock.close()
    except OSError as e:
        return Resp(0, {}, repr(e).encode())
    if not received.startswith(b"HTTP/"):
        return Resp(0, {}, b"no response (connection reset before the server answered)")
    head_raw, _, body = received.partition(b"\r\n\r\n")
    lines = head_raw.decode(errors="replace").split("\r\n")
    headers = dict(line.split(": ", 1) for line in lines[1:] if ": " in line)
    return Resp(int(lines[0].split()[1]), headers, body)


def record(cid, status, expect, observed, note=""):
    RESULTS.append({"id": cid, "status": status, "expect": expect, "observed": observed, "note": note})
    print(f"[{status:4}] {cid}: expect {expect} | observed {observed}" + (f" | {note}" if note else ""))


def check(cid, resp, status, code=None, note=""):
    ok = resp.status == status and (code is None or resp.code == code)
    envelope = resp.err is not None and "message" in resp.err if status >= 400 else True
    obs = f"{resp.status}" + (f" {resp.code}" if resp.code else "")
    exp = f"{status}" + (f" {code}" if code else "")
    if ok and not envelope:
        record(cid, "FAIL", exp, obs, "error envelope malformed")
    else:
        record(cid, "PASS" if ok else "FAIL", exp, obs, note)
    return ok


def skip(cid, why):
    record(cid, "SKIP", "-", "-", why)


# --------------------------------------------------------------------------- schema helpers

try:
    import jsonschema  # type: ignore
except Exception:  # pragma: no cover
    jsonschema = None

SPEC: dict = {}


def _fmt(e):
    return ("/".join(str(p) for p in e.absolute_path) + ": " + e.message)[:200]


def validate_component(cid, name, instance):
    if jsonschema is None or not SPEC:
        return skip(cid, "jsonschema or served spec not available")
    schema = {"$ref": f"#/components/schemas/{name}", "components": SPEC["components"]}
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(instance), key=str)
    record(cid, "PASS" if not errs else "FAIL", f"valid {name}", "valid" if not errs else _fmt(errs[0]))


def validate_file(cid, fname, instance):
    d = os.environ.get("HUF_SCHEMA_DIR")
    if jsonschema is None or not d or not os.path.exists(os.path.join(d, fname)):
        return skip(cid, "jsonschema or HUF_SCHEMA_DIR not available")
    schema = json.load(open(os.path.join(d, fname)))
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(instance), key=str)
    record(cid, "PASS" if not errs else "FAIL", f"valid {fname}", "valid" if not errs else _fmt(errs[0]))


# --------------------------------------------------------------------------- sections


def section_spec():
    global SPEC
    r = call("GET", f"{API}/openapi.json")
    if not (r.status == 200 and isinstance(r.json, dict)):
        return record("spec.served", "FAIL", "200 JSON", str(r.status))
    SPEC = r.json
    record("spec.served", "PASS", "200 JSON", f"openapi {SPEC.get('openapi')}, {len(SPEC.get('paths', {}))} paths")
    try:
        from openapi_spec_validator import validate  # type: ignore
        validate(SPEC)
        record("spec.valid", "PASS", "valid OpenAPI", "valid")
        snap = os.environ.get("HUF_SPEC_SNAPSHOT")
        if snap:
            validate(json.load(open(snap)))
            record("spec.snapshot.valid", "PASS", "valid OpenAPI", "valid")
            same = json.load(open(snap)) == SPEC
            record("spec.snapshot.equal", "PASS" if same else "FAIL", "served == snapshot", "equal" if same else "differs")
    except ImportError:
        skip("spec.valid", "openapi-spec-validator not installed")
    paths = SPEC["paths"]
    wanted = ["/decisions/run", "/decisions/calls", "/decisions/calls/{call_id}", "/decisions/policies",
              "/decisions/policies/{policy_name}", "/decisions/policies/{policy_name}/versions", "/decisions/models",
              "/decisions/stats", "/decisions/evals/{eval_set}/runs", "/decisions/evals/runs/{run_id}",
              "/compat/openai/decisions", "/compat/systemone"]
    missing = [p for p in wanted if API + p not in paths]
    record("spec.decision_paths", "PASS" if not missing else "FAIL", "12 decision paths", f"missing={missing}")
    n_examples = json.dumps(SPEC).count('"example')
    record("spec.examples", "INFO", "request/response examples", f"{n_examples} example keys in the whole document",
           "spec carries no examples; requests below are hand-built from the schemas")
    for p in wanted:
        for m, op in paths.get(API + p, {}).items():
            codes = set(op["responses"])
            if p == "/decisions/run" and not {"401", "403", "409", "422", "429", "502", "503"} <= codes:
                record("spec.run.codes", "FAIL", "401,403,409,422,429,502,503 documented", sorted(codes))
    sec = SPEC.get("components", {}).get("securitySchemes", {})
    record("spec.security", "PASS" if "ApiKeyAuth" in sec else "FAIL", "ApiKeyAuth header scheme", list(sec))


def section_routes():
    k = KEYS["ALL"]
    if KILL_OFF:
        return skip("routes.*", "kill switch off: see kill-switch section")
    nonce = f"{TAG}-{uuid.uuid4().hex[:8]}"
    body = dict(RUN_BODY, metadata={"origin_ref": nonce})
    validate_file("schema.run_request", "decision-run-request.v1.json", body)
    r = call("POST", f"{API}/decisions/run", k, body)
    if check("route.run", r, 200):
        validate_component("schema.run_response.spec", "DecisionRunResponse", r.data)
        validate_file("schema.run_response.file", "decision-run-response.v1.json", r.data)
        rs = (r.data or {}).get("status")
        record("route.run.decision_status", "INFO", "success", rs,
               "HTTP 200 with a failed decision (error_code=%s); status 'failed' is not mapped to an error envelope"
               % ((r.data.get("response") or {}).get("error_code")) if rs == "failed" else "")
        cid = r.data.get("decision_call")
        if cid:
            g = call("GET", f"{API}/decisions/calls/{cid}", k)
            if check("route.call.get", g, 200):
                validate_component("schema.call.spec", "DecisionCall", g.data)
                validate_file("schema.call.file", "decision-call.v1.json", g.data)
    lc = call("GET", f"{API}/decisions/calls", k, query="limit=2")
    check("route.calls.list", lc, 200)
    if lc.status == 200:
        validate_component("schema.calls.list", "DecisionCallList", lc.data)
    lp = call("GET", f"{API}/decisions/policies", k)
    check("route.policies.list", lp, 200)
    if lp.status == 200:
        validate_component("schema.policies.list", "DecisionPolicyList", lp.data)
    gp = call("GET", f"{API}/decisions/policies/{POLICY}", k)
    if check("route.policies.get", gp, 200):
        validate_component("schema.policy.spec", "DecisionPolicy", gp.data)
        validate_file("schema.policy.file", "decision-policy.v1.json", gp.data)
    lv = call("GET", f"{API}/decisions/policies/{POLICY}/versions", k)
    if check("route.policies.versions", lv, 200):
        validate_component("schema.versions.list", "DecisionPolicyVersionList", lv.data)
        items = (lv.data or {}).get("items") or []
        if items:
            validate_file("schema.version.file", "decision-policy-version.v1.json", items[0])
    lm = call("GET", f"{API}/decisions/models", k)
    if check("route.models", lm, 200):
        validate_component("schema.models.list", "DecisionModelList", lm.data)
        items = (lm.data or {}).get("items") or []
        if items:
            validate_file("schema.model.file", "decision-model.v1.json", items[0])
        leaked = [s for s in ("api_key", "secret", "password") if s in json.dumps(lm.json).lower()]
        record("route.models.no_secrets", "PASS" if not leaked else "FAIL", "no secret-like keys", leaked or "none")
    st = call("GET", f"{API}/decisions/stats", k, query=f"policy={POLICY}")
    if check("route.stats", st, 200):
        validate_component("schema.stats", "DecisionStats", st.data)
    check("route.stats.no_policy", call("GET", f"{API}/decisions/stats", k), 422, "invalid_request",
          "policy is required; documented as invalid_request")
    check("route.eval.start.invalid_body", call("POST", f"{API}/decisions/evals/{TAG}-nope/runs", k, {}), 422, "invalid_request")
    check("route.eval.start.missing_set", call("POST", f"{API}/decisions/evals/{TAG}-nope/runs", k, {"deployments": [DEPLOYMENT]}), 404)
    check("route.eval.get.missing_run", call("GET", f"{API}/decisions/evals/runs/{TAG}-nope", k), 404)
    check("route.call.get.missing", call("GET", f"{API}/decisions/calls/{TAG}-nope", k), 404, "not_found")
    check("route.policy.get.missing", call("GET", f"{API}/decisions/policies/{TAG}-nope", k), 404, "policy_not_found")
    check("route.versions.missing_policy", call("GET", f"{API}/decisions/policies/{TAG}-nope/versions", k), 404)
    check("route.run.unknown_policy", call("POST", f"{API}/decisions/run", k, {"policy": f"{TAG}-nope", "state": {}}),
          404, "policy_not_found")
    check("route.run.unknown_version",
          call("POST", f"{API}/decisions/run", k, {"policy": POLICY, "state": {}, "policy_version": 999}), 404,
          "policy_not_found")
    check("route.run.unknown_deployment",
          call("POST", f"{API}/decisions/run", k, {"deployment": f"{TAG}-nope",
                                                    "questions": [{"id": "q", "kind": "judge", "instructions": "x"}]}),
          502, "deployment_unavailable")
    r = call("POST", f"{API}/decisions/run", k, {"deployment": DEPLOYMENT, "state": {},
                                                  "questions": [{"id": "q", "kind": "judge", "instructions": "x"}],
                                                  "metadata": {"origin_ref": nonce + "-adhoc"}})
    record("route.run.adhoc_admin", "INFO", "200 (admin key)", f"{r.status} {r.code or (r.data or {}).get('status')}")
    # compat routes are default-off
    for path in ("/compat/openai/decisions", "/compat/systemone"):
        r = call("POST", f"{API}{path}", k, {})
        record(f"route.compat{path}", "INFO", "default-off => 404/403/501", f"{r.status} {r.code}")
    pg = call("GET", f"{API}/decisions/calls", k, query="limit=1")
    nxt = (pg.data or {}).get("next_cursor")
    if nxt:
        check("route.calls.cursor", call("GET", f"{API}/decisions/calls", k, query=f"limit=1&cursor={nxt}"), 200)
    check("route.calls.bad_cursor", call("GET", f"{API}/decisions/calls", k, query="cursor=abc"), 422, "invalid_request")
    r = call("GET", f"{API}/decisions/calls", k, query="limit=100000")
    record("route.calls.limit_clamped", "PASS" if r.status in (200, 400, 422) else "FAIL", "200 clamped or 4xx", r.status)
    r = call("DELETE", f"{API}/decisions/run", k)
    record("route.run.wrong_method", "PASS" if 400 <= r.status < 500 else "FAIL", "4xx", f"{r.status} {r.code}")


def section_auth():
    ALL = KEYS["ALL"]
    run = lambda key, **kw: call("POST", f"{API}/decisions/run", key, dict(RUN_BODY, metadata={"origin_ref": TAG + "-auth"}), **kw)
    read_paths = [("GET", f"{API}/decisions/policies"), ("GET", f"{API}/decisions/models"),
                  ("GET", f"{API}/decisions/calls"), ("GET", f"{API}/decisions/stats?policy={POLICY}")]
    check("auth.nokey.run", call("POST", f"{API}/decisions/run", None, RUN_BODY), 401, "authentication_required")
    check("auth.nokey.read", call("GET", f"{API}/decisions/policies"), 401, "authentication_required")
    check("auth.garbage_key", call("GET", f"{API}/decisions/policies", "huf_sk_" + "x" * 40), 401, "authentication_required")
    check("auth.bearer_not_accepted",
          call("GET", f"{API}/decisions/policies", None, headers={"Authorization": f"Bearer {ALL}"}), 401)
    for n, status_code in (("REVOKED", 401), ("EXPIRED", 401)):
        if KEYS[n]:
            check(f"auth.{n.lower()}.run", run(KEYS[n]), status_code, "authentication_required")
            check(f"auth.{n.lower()}.read", call("GET", f"{API}/decisions/policies", KEYS[n]), status_code,
                  "authentication_required")
        else:
            skip(f"auth.{n.lower()}", f"HUF_KEY_{n} not set")
    # wrong scope, one key per scope against each scope class
    need = {"run": ("ONLY_RUN",), "read": ("ONLY_READ",), "evaluate": ("ONLY_EVALUATE",), "admin": ("ONLY_ADMIN",)}
    ops = {
        "run": lambda key: run(key),
        "read": lambda key: call("GET", f"{API}/decisions/policies", key),
        "evaluate": lambda key: call("POST", f"{API}/decisions/evals/{TAG}-nope/runs", key, {}),
    }
    for scope, fn in ops.items():
        for held in ("run", "read", "evaluate", "admin"):
            kn = f"ONLY_{held.upper()}"
            if not KEYS[kn]:
                skip(f"auth.scope.{scope}.with_{held}", f"HUF_KEY_{kn} not set")
                continue
            r = fn(KEYS[kn])
            if held == scope:
                ok = r.status != 403 or r.code != "scope_missing"
                record(f"auth.scope.{scope}.with_{held}", "PASS" if ok else "FAIL", "not scope_missing", f"{r.status} {r.code}")
            else:
                check(f"auth.scope.{scope}.with_{held}", r, 403, "scope_missing")
    if KEYS["NODEC"]:
        check("auth.scope.none.run", run(KEYS["NODEC"]), 403, "scope_missing")
        check("auth.scope.none.read", call("GET", f"{API}/decisions/policies", KEYS["NODEC"]), 403, "scope_missing")
    # admin-only features need decisions:admin scope
    if KEYS["ONLY_RUN"]:
        r = call("POST", f"{API}/decisions/run", KEYS["ONLY_RUN"], {"deployment": DEPLOYMENT, "state": {},
                 "questions": [{"id": "q", "kind": "judge", "instructions": "x"}]})
        check("auth.adhoc_needs_admin", r, 403, "scope_missing")
    # valid scopes, owner lacks capability
    if KEYS["NOCAP"]:
        check("auth.nocap.run", run(KEYS["NOCAP"]), 403, "authorization_failed")
        for i, (m, p) in enumerate(read_paths):
            check(f"auth.nocap.read{i}", call(m, p, KEYS["NOCAP"]), 403, "authorization_failed")
        check("auth.nocap.eval", call("POST", f"{API}/decisions/evals/{TAG}-nope/runs", KEYS["NOCAP"], {}), 403,
              "authorization_failed")
    else:
        skip("auth.nocap", "HUF_KEY_NOCAP not set")
    # policy exposure
    if not KILL_OFF:
        check("auth.policy_no_api_access.run", call("POST", f"{API}/decisions/run", ALL, {"policy": POLICY_NO_API, "state": {}}),
              403, "api_access_denied")
        check("auth.policy_no_api_access.get", call("GET", f"{API}/decisions/policies/{POLICY_NO_API}", ALL), 403,
              "api_access_denied")
        r = call("GET", f"{API}/decisions/policies", ALL)
        names = [i.get("name") for i in (r.data or {}).get("items", [])]
        record("auth.policy_no_api_access.list_hidden", "PASS" if POLICY_NO_API not in names else "FAIL",
               "not listed", f"listed={POLICY_NO_API in names}")
        check("auth.policy_disabled.run", call("POST", f"{API}/decisions/run", ALL, {"policy": POLICY_DISABLED, "state": {}}),
              404, "policy_not_found")


def section_kill_switch():
    if not KILL_OFF:
        return skip("killswitch.*", "set HUF_EXPECT_KILL_SWITCH=off after switching Agent Settings.decision_runtime_enabled off")
    ALL = KEYS["ALL"]
    check("killswitch.run", call("POST", f"{API}/decisions/run", ALL, dict(RUN_BODY, metadata={"origin_ref": TAG + "-ks"})),
          503, "decision_runtime_disabled")
    check("killswitch.run.adhoc", call("POST", f"{API}/decisions/run", ALL, {"deployment": DEPLOYMENT, "state": {},
          "questions": [{"id": "q", "kind": "judge", "instructions": "x"}]}), 503, "decision_runtime_disabled")
    check("killswitch.run.invalid_body_first", call("POST", f"{API}/decisions/run", ALL, {"nope": 1}), 422, "invalid_request",
          "validation precedes the kill-switch check; recorded as observed")
    check("killswitch.run.wrong_scope", call("POST", f"{API}/decisions/run", KEYS["ONLY_READ"], RUN_BODY) if KEYS["ONLY_READ"]
          else call("POST", f"{API}/decisions/run", None, RUN_BODY), 403 if KEYS["ONLY_READ"] else 401)
    for n, p in (("policies", "/decisions/policies"), ("models", "/decisions/models"), ("calls", "/decisions/calls"),
                 ("stats", f"/decisions/stats?policy={POLICY}")):
        r = call("GET", API + p, ALL)
        record(f"killswitch.read.{n}", "INFO", "read routes stay available (config is still allowed)", f"{r.status} {r.code}")
    r = call("POST", f"{API}/decisions/evals/{TAG}-nope/runs", ALL, {"deployments": [DEPLOYMENT]})
    record("killswitch.eval.start", "INFO", "503 (runs a model) or 404", f"{r.status} {r.code}")
    for path in ("/compat/openai/decisions", "/compat/systemone"):
        r = call("POST", API + path, ALL, {})
        record(f"killswitch.compat{path}", "INFO", "503 or default-off", f"{r.status} {r.code}")


def _deep(n, leaf):
    s = leaf
    for _ in range(n):
        s = {"a": s}
    return s


def section_fuzz():
    if KILL_OFF:
        return skip("fuzz.*", "kill switch off")
    k = KEYS["ALL"]
    url = f"{API}/decisions/run"
    cases = {
        "empty_object": {},
        "null_body": None,
        "array_body": [],
        "string_body": "x",
        "policy_int": {"policy": 123, "state": {}},
        "policy_list": {"policy": [POLICY], "state": {}},
        "policy_dict": {"policy": {"a": 1}, "state": {}},
        "policy_null_questions_null": {"policy": None, "questions": None},
        "policy_empty_string": {"policy": "", "state": {}},
        "policy_unicode": {"policy": "‮\u0000\U0001f4a5é中文", "state": {}},
        "policy_sql": {"policy": "x' OR '1'='1 --", "state": {}},
        "policy_path": {"policy": "../../etc/passwd", "state": {}},
        "policy_long": {"policy": "a" * 100000, "state": {}},
        "policy_version_obj": {"policy": POLICY, "policy_version": {"a": 1}, "state": {}},
        "policy_version_negative": {"policy": POLICY, "policy_version": -1, "state": {}},
        "policy_version_float": {"policy": POLICY, "policy_version": 1.5, "state": {}},
        "policy_version_bool": {"policy": POLICY, "policy_version": True, "state": {}},
        "policy_version_huge_int": {"policy": POLICY, "policy_version": 10 ** 40, "state": {}},
        "candidates_string": {"policy": POLICY, "state": {}, "candidates": "abc"},
        "candidates_nulls": {"policy": POLICY, "state": {}, "candidates": [None]},
        "candidates_dup_ids": {"policy": POLICY, "state": {}, "candidates": [{"id": "a"}, {"id": "a"}]},
        "candidate_id_obj": {"policy": POLICY, "state": {}, "candidates": [{"id": {"x": 1}}]},
        "candidate_id_long": {"policy": POLICY, "state": {}, "candidates": [{"id": "x" * 100000}]},
        "candidate_desc_obj": {"policy": POLICY, "state": {}, "candidates": [{"id": "a", "description": {"x": 1}}]},
        "candidates_many": {"policy": POLICY, "state": {}, "candidates": [{"id": f"c{i}"} for i in range(5000)]},
        "metadata_string": {"policy": POLICY, "state": {}, "metadata": "x"},
        "metadata_list": {"policy": POLICY, "state": {}, "metadata": [1]},
        "metadata_big": {"policy": POLICY, "state": {}, "metadata": {"a": "x" * 5000}},
        "metadata_origin_ref_long": {"policy": POLICY, "state": {}, "metadata": {"origin_ref": "x" * 500}},
        "metadata_origin_ref_obj": {"policy": POLICY, "state": {}, "metadata": {"origin_ref": {"a": 1}}},
        "unknown_field": {"policy": POLICY, "state": {}, "zzz": 1},
        "both_policy_and_questions": {"policy": POLICY, "questions": [{}], "state": {}},
        "questions_not_list": {"questions": "x", "deployment": DEPLOYMENT},
        "questions_empty_list": {"questions": [], "deployment": DEPLOYMENT},
        "questions_elem_int": {"questions": [1], "deployment": DEPLOYMENT},
        "questions_bad_kind": {"questions": [{"id": "q", "kind": "zzz", "instructions": "x"}], "deployment": DEPLOYMENT},
        "questions_missing_fields": {"questions": [{}], "deployment": DEPLOYMENT},
        "deployment_int": {"questions": [{"id": "q", "kind": "judge", "instructions": "x"}], "deployment": 5},
        "state_string": {"policy": POLICY, "state": "just text"},
        "state_list": {"policy": POLICY, "state": [1, 2, 3]},
        "state_null": {"policy": POLICY, "state": None},
        "state_missing": {"policy": POLICY},
        "state_unicode": {"policy": POLICY, "state": {"text": "\u0000\ud800 \U0001f4a9 ‮ ́" * 50}},
        "state_depth_100": {"policy": POLICY, "state": _deep(100, 1)},
        "state_depth_900": {"policy": POLICY, "state": _deep(900, 1)},
        "state_numbers": {"policy": POLICY, "state": {"a": 1e308, "b": -0.0, "c": 10 ** 30}},
        "state_1mb": {"policy": POLICY, "state": {"text": "A" * (1024 * 1024)}},
    }
    for name, body in cases.items():
        data = None
        try:
            data = json.dumps(body, allow_nan=False).encode()
        except Exception:
            data = json.dumps(body).encode()
        if isinstance(body, dict) and "policy" in body and isinstance(body["policy"], (str, type(None))) is False:
            pass
        r = call("POST", url, k, raw_body=data)
        fuzz_verdict(f"fuzz.{name}", r)
    raws = {
        "raw_invalid_json": b"{not json",
        "raw_empty": b"",
        "raw_truncated": b'{"policy": "' + POLICY.encode(),
        "raw_bom": b"\xef\xbb\xbf" + json.dumps(RUN_BODY).encode(),
        "raw_invalid_utf8": b'{"policy": "\xff\xfe", "state": {}}',
        "raw_nan": b'{"policy": "%s", "state": NaN}' % POLICY.encode(),
        "raw_dup_keys": b'{"policy": "a", "policy": "%s", "state": {}}' % POLICY.encode(),
        "raw_depth_5000": b"[" * 5000 + b"]" * 5000,
        "raw_depth_obj_20000": (b'{"a":' * 20000) + b"1" + (b"}" * 20000),
        "raw_huge_10mb": b'{"policy":"%s","state":{"t":"%s"}}' % (POLICY.encode(), b"A" * (10 * 1024 * 1024)),
        "raw_huge_60mb": b'{"policy":"%s","state":{"t":"%s"}}' % (POLICY.encode(), b"A" * (60 * 1024 * 1024)),
    }
    for name, raw in raws.items():
        resp = call_large(url, k, raw) if len(raw) > 20 * 1024 * 1024 else call("POST", url, k, raw_body=raw)
        fuzz_verdict(f"fuzz.{name}", resp)
    fuzz_verdict("fuzz.content_type_text", call("POST", url, k, raw_body=json.dumps(RUN_BODY).encode(), ctype="text/plain"))
    fuzz_verdict("fuzz.content_type_form", call("POST", url, k, raw_body=b"policy=" + POLICY.encode() + b"&state=x",
                                                ctype="application/x-www-form-urlencoded"))
    fuzz_verdict("fuzz.content_type_xml", call("POST", url, k, raw_body=b"<a/>", ctype="application/xml"))
    fuzz_verdict("fuzz.idempotency_key_201", call("POST", url, k, RUN_BODY, headers={"Idempotency-Key": "k" * 201}),
                 want=422)
    fuzz_verdict("fuzz.idempotency_key_unicode", call("POST", url, k, RUN_BODY,
                 headers={"Idempotency-Key": "k-é".encode("utf-8").decode("latin-1")}))
    fuzz_verdict("fuzz.query_junk_on_get", call("GET", f"{API}/decisions/calls", k, query="limit=abc&cursor=-5&status=%00"))
    fuzz_verdict("fuzz.limit_negative", call("GET", f"{API}/decisions/calls", k, query="limit=-1"))
    fuzz_verdict("fuzz.limit_nan", call("GET", f"{API}/decisions/calls", k, query="limit=NaN"))
    fuzz_verdict("fuzz.filter_array", call("GET", f"{API}/decisions/calls", k, query="status[]=a&status[]=b"))
    fuzz_verdict("fuzz.path_unicode", call("GET", f"{API}/decisions/policies/%E2%80%AE%00%F0%9F%92%A5", k))
    fuzz_verdict("fuzz.path_traversal", call("GET", f"{API}/decisions/calls/..%2f..%2fetc%2fpasswd", k))
    long_path = call("GET", f"{API}/decisions/calls/" + "a" * 5000, k)
    if long_path.err is None and long_path.status in (400, 414):
        # The HTTP server (gunicorn limit_request_line, 4094 bytes; nginx large_client_header_buffers)
        # refuses the request line before the app runs, so no v1 envelope can be produced there.
        record("fuzz.path_long", "INFO", "4xx", f"{long_path.status}", "rejected by the HTTP server before the app runs; no envelope possible")
    else:
        fuzz_verdict("fuzz.path_long", long_path)
    fuzz_verdict("fuzz.stats_policy_obj", call("GET", f"{API}/decisions/stats", k, query="policy[a]=1"))
    fuzz_verdict("fuzz.stats_dates_bad", call("GET", f"{API}/decisions/stats", k, query=f"policy={POLICY}&from_date=zzz&to_date=1"))
    fuzz_verdict("fuzz.eval_body_junk", call("POST", f"{API}/decisions/evals/x/runs", k, raw_body=b"[1,2,3]"))
    fuzz_verdict("fuzz.eval_body_deep", call("POST", f"{API}/decisions/evals/x/runs", k, {"a": _deep(900, 1)}))


def fuzz_verdict(cid, r, want=None):
    obs = f"{r.status} {r.code or ''}".strip()
    if r.status == 0:
        return record(cid, "FAIL", "4xx envelope", obs, "connection error: " + r.raw.decode(errors="replace")[:100])
    if r.status >= 500 and r.status != 502:
        return record(cid, "FAIL", "4xx (not 5xx)", obs, r.raw[:120].decode(errors="replace"))
    if r.status == 200:
        return record(cid, "INFO", "4xx or accepted", obs, "accepted as valid input")
    if r.status == 502:
        return record(cid, "INFO", "4xx", obs, "502 deployment_unavailable (provider side)")
    envelope = r.err is not None
    ok = envelope and (want is None or r.status == want)
    record(cid, "PASS" if ok else "FAIL", f"{want or '4xx'} + envelope", obs,
           "" if ok else ("no error envelope (framework page?) " + r.raw[:100].decode(errors="replace") if not envelope else ""))


def _idem_cache_key(user, key, credential=""):
    """Cache key of the idempotency record: the namespace is user, credential id and key."""
    return "huf_dr_idem:" + hashlib.sha256(f"{user}:{credential}:{key}".encode()).hexdigest()[:40]


def _replayed(resp):
    return {k.lower(): v for k, v in resp.headers.items()}.get("idempotent-replayed", "").lower() == "true"


def section_idempotency():
    if KILL_OFF:
        return skip("idem.*", "kill switch off")
    k = KEYS["ALL"]
    url = f"{API}/decisions/run"
    mk = lambda tag, extra=None: dict(RUN_BODY, metadata={"origin_ref": f"{TAG}-idem-{tag}"}, **(extra or {}))
    # baseline behaviours (documented, should pass today)
    key = f"{TAG}-base-{uuid.uuid4().hex[:10]}"
    a = call("POST", url, k, mk("a"), headers={"Idempotency-Key": key})
    b = call("POST", url, k, mk("a"), headers={"Idempotency-Key": key})
    same = a.status == 200 and b.status == 200 and a.data.get("decision_call") == b.data.get("decision_call")
    header = _replayed(b)
    clean = "idempotent_replay" not in (b.data or {})
    record("idem.baseline.replay_same_body", "PASS" if same and header and clean else "FAIL",
           "same decision_call, Idempotent-Replayed: true header, no idempotent_replay key in the body",
           f"{a.status}/{b.status} same_call={same} replay_header={header} body_key_absent={clean}")
    record("idem.baseline.live_has_no_replay_header", "PASS" if not _replayed(a) else "FAIL",
           "no Idempotent-Replayed header on the first response", f"{_replayed(a)}")
    c = call("POST", url, k, mk("different"), headers={"Idempotency-Key": key})
    check("idem.baseline.conflict_in_cache_window", c, 409, "idempotency_conflict")

    # gap 2: cache evicted, same key + different body must 409 but falls through to find_replay
    evict = os.environ.get("HUF_EVICT_CMD")
    if not evict:
        skip("idem.gap2.evicted_different_body_must_409", "HUF_EVICT_CMD not set (needs a way to delete the cache entry)")
        skip("idem.gap2.evicted_same_body_replay_shape", "HUF_EVICT_CMD not set")
    else:
        user = os.environ.get("HUF_KEY_ALL_OWNER", "Administrator")
        credential = os.environ.get("HUF_KEY_ALL_ID", "")
        key2 = f"{TAG}-gap2-{uuid.uuid4().hex[:10]}"
        first = call("POST", url, k, mk("g2a"), headers={"Idempotency-Key": key2})
        env = dict(os.environ, IDEM_CACHE_KEY=_idem_cache_key(user, key2, credential))
        subprocess.run(evict, shell=True, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        second = call("POST", url, k, mk("g2b-different"), headers={"Idempotency-Key": key2})
        ok = second.status == 409 and second.code == "idempotency_conflict"
        record("idem.gap2.evicted_different_body_must_409", "PASS" if ok else "FAIL", "409 idempotency_conflict",
               f"{second.status} {second.code or ''} response_is_null={(second.data or {}).get('response') is None} "
               f"keys={sorted((second.data or {}).keys())}",
               "needs HUF_KEY_ALL_ID so the evicted cache entry is the one the server uses")
        subprocess.run(evict, shell=True, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        third = call("POST", url, k, mk("g2a"), headers={"Idempotency-Key": key2})
        live_keys = sorted((first.data or {}).keys())
        stub_keys = sorted((third.data or {}).keys())
        live_resp_keys = sorted(((first.data or {}).get("response") or {}).keys())
        replay_resp_keys = sorted(((third.data or {}).get("response") or {}).keys())
        same_shape = (third.status == 200 and (third.data or {}).get("response") is not None
                      and live_keys == stub_keys and live_resp_keys == replay_resp_keys
                      and _replayed(third) and "idempotent_replay" not in (third.data or {}))
        record("idem.gap2.evicted_same_body_replay_shape", "PASS" if same_shape else "FAIL",
               "replay has the same keys as the live response (full response, not null), header Idempotent-Replayed: true, no body flag",
               f"{third.status} response_is_null={(third.data or {}).get('response') is None} live_keys={live_keys} replay_keys={stub_keys} "
               f"response_keys_equal={live_resp_keys == replay_resp_keys} header={_replayed(third)}")

    # gap 3: keys of the same user with different scopes share replays
    if not KEYS["ONLY_RUN"]:
        skip("idem.gap3.cross_credential_replay", "HUF_KEY_ONLY_RUN not set")
    else:
        key3 = f"{TAG}-gap3-{uuid.uuid4().hex[:10]}"
        admin_resp = call("POST", url, k, mk("g3"), headers={"Idempotency-Key": key3})
        low_resp = call("POST", url, KEYS["ONLY_RUN"], mk("g3"), headers={"Idempotency-Key": key3})
        replayed = low_resp.status == 200 and _replayed(low_resp)
        shares_call = low_resp.status == 200 and (low_resp.data or {}).get("decision_call") == (admin_resp.data or {}).get("decision_call")
        record("idem.gap3.cross_credential_independent", "PASS" if low_resp.status == 200 and not (replayed or shares_call) else "FAIL",
               "the same key on another credential is an independent request: executed fresh, own decision_call, no replay header",
               f"{low_resp.status} replay_header={replayed} same_decision_call={shares_call}")
        # ... and it does not see conflicts caused by the other credential's body either
        key3b = f"{TAG}-gap3b-{uuid.uuid4().hex[:10]}"
        call("POST", url, k, mk("g3b"), headers={"Idempotency-Key": key3b})
        other = call("POST", url, KEYS["ONLY_RUN"], mk("g3b-other-body"), headers={"Idempotency-Key": key3b})
        record("idem.gap3.cross_credential_no_conflict", "PASS" if other.status == 200 and not _replayed(other) else "FAIL",
               "another credential's use of the key with a different body runs fresh: no 409, no replay",
               f"{other.status} {other.code or ''} replay_header={_replayed(other)}")

    # gap 4: host-local filelock; on one host serialization works, so this documents what one host proves
    key4 = f"{TAG}-gap4-{uuid.uuid4().hex[:10]}"
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda _: call("POST", url, k, mk("g4"), headers={"Idempotency-Key": key4}), range(8)))
    calls = {(r.data or {}).get("decision_call") for r in res if r.status == 200}
    codes = sorted({f"{r.status} {r.code or ''}".strip() for r in res})
    record("idem.gap4.concurrent_same_key_single_execution", "PASS" if len(calls) == 1 else "FAIL",
           "8 parallel same-key requests => exactly 1 decision_call", f"distinct_calls={len(calls)} statuses={codes}",
           "single host only; the cross-host race (filelock is host-local) cannot be shown from one bench: UNVERIFIED")

    # misc idempotency edge cases
    r = call("POST", url, k, mk("blank"), headers={"Idempotency-Key": "   "})
    record("idem.blank_key_treated_as_absent", "INFO", "runs without idempotency", f"{r.status} {r.code or ''}")
    r1 = call("POST", url, k, mk("fuzzy"), headers={"Idempotency-Key": f"{TAG}-ordering"})
    reordered = {"metadata": mk("fuzzy")["metadata"], "state": RUN_BODY["state"], "policy": POLICY}
    r2 = call("POST", url, k, reordered, headers={"Idempotency-Key": f"{TAG}-ordering"})
    record("idem.key_order_independent_hash", "PASS" if r2.status == 200 else "FAIL", "200 replay (same JSON, reordered keys)",
           f"{r1.status}/{r2.status} {r2.code or ''}")
    key5 = f"{TAG}-err-{uuid.uuid4().hex[:8]}"
    e1 = call("POST", url, k, {"policy": f"{TAG}-nope", "state": {}}, headers={"Idempotency-Key": key5})
    e2 = call("POST", url, k, mk("after-error"), headers={"Idempotency-Key": key5})
    record("idem.error_does_not_poison_key", "PASS" if e2.status != 409 else "FAIL", "key reusable after a 4xx",
           f"{e1.status}->{e2.status} {e2.code or ''}")


def main():
    if not BASE or not KEYS["ALL"]:
        sys.exit("HUF_BASE_URL and HUF_KEY_ALL are required")
    strict = "--strict" in sys.argv
    section_spec()
    section_routes()
    section_auth()
    section_kill_switch()
    section_fuzz()
    section_idempotency()
    counts: dict[str, int] = {}
    for r in RESULTS:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("\nSUMMARY", json.dumps(counts, sort_keys=True))
    if "--json" in sys.argv:
        out = sys.argv[sys.argv.index("--json") + 1]
        json.dump({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "counts": counts, "results": RESULTS}, open(out, "w"), indent=1)
    bad = counts.get("FAIL", 0) + (counts.get("GAP", 0) if strict else 0)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
