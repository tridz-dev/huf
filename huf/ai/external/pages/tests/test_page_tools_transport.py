# ruff: noqa: S101, TRY003
"""HTTP edge, error wording, savepoints and the Builder adapter (its service is faked: another package owns it)."""

import json
from types import SimpleNamespace

import pytest

SPEC = {"route": "courses", "title": "Courses", "archetype": "listing"}


class Service:
	"""Records calls and answers in the shape of ``builder_authoring.service``."""

	def __init__(self, site):
		self.site, self.calls = site, []

	def _made(self):
		return {"page": "page-1", "route": "courses", "revision": "r1", "digest": "d1"}

	def create(self, spec):
		self.calls.append(("create", spec))
		self.site.db.rows("Builder Page")["page-1"] = {"name": "page-1"}
		if spec.get("title") == "Broken":
			raise RuntimeError("after the insert")
		return {**self._made(), "published": False, "findings": []}

	def validate(self, spec):
		return {"ok": True, "outline": "h1ab [hero]\n  h2cd h1 \"Hi\"\nh3ef [footer]", "digest": "d1", "exposure": None}

	def patch(self, page, revision, ops, dry_run=False):
		self.calls.append(("patch", page, revision, dry_run))
		return {**self._made(), "revision": "r2", "diff": []}

	def publish_review(self, page, revision):
		return {
			**self._made(), "title": "Courses", "guest_visible": True, "becomes_home": False, "preview_url": "https://a/preview?x=1",
			"exposure": {"doctype": "Course", "records": len(self.calls)},
		}  # fmt: skip

	def publish(self, page, revision, digest):
		self.calls.append(("publish", page, revision, digest))
		return {"page": page, "published": True, "route": "courses", "url": "https://a/courses"}


@pytest.fixture
def service(client, monkeypatch):
	fake = Service(client.site)
	monkeypatch.setattr(client.builder, "_service", lambda: fake)
	return fake


# --------------------------------------------------------------------- HTTP
@pytest.mark.parametrize("method", ["GET", "DELETE", "HEAD"])
def test_other_methods_get_405(client, method):
	client.site.request = SimpleNamespace(method=method)
	response = client.dispatch.handle_mcp_request(client.context())
	assert (response.status_code, response.headers["Allow"]) == (405, "POST")


def post(client, method, context=None, **params):
	body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
	client.site.request = SimpleNamespace(method="POST", get_data=lambda cache=True: body)
	return client.dispatch.handle_mcp_request(context or client.context())


def test_page_flag_alone_opens_the_endpoint(client):
	assert len(post(client, "tools/list")["result"]["tools"]) == 8
	client.site.conf["huf_mcp_page_authoring"] = 0
	assert post(client, "tools/list")["error"]["code"] == -32601


def test_browser_session_is_refused(client):
	assert "browser sessions" in post(client, "tools/list", client.context(mode="session"))["error"]["message"]


# --------------------------------------------------------------------- Builder adapter
def test_builder_create_replays_and_rolls_back(client, service):
	args = {"surface": "builder", "spec": SPEC, "idempotency_key": "a"}
	assert client.call("create", **args)["page"] == "page-1"
	assert client.call("create", **args)["idempotent_replay"]
	assert len(service.calls) == 1
	client.site.db.tables = {}
	client.site.db.commit()
	broken = {"surface": "builder", "spec": {**SPEC, "title": "Broken"}, "idempotency_key": "b"}
	assert client.refused("create", **broken)["code"] == "execution_failed"
	assert not client.site.db.committed.get("Builder Page")


def test_same_key_of_another_credential_is_another_create(client, service):
	args = {"surface": "builder", "spec": SPEC, "idempotency_key": "a"}
	client.call("create", **args)
	client.call("create", client.context(credential="key-2"), **args)
	assert len(service.calls) == 2


def test_validate_drops_what_the_caller_does_not_need(client, service):
	result = client.call("validate", surface="builder", spec=SPEC)
	assert result["outline"].splitlines() == ["h1ab [hero]", "h3ef [footer]"] and "exposure" not in result


def test_builder_publish_ignores_record_counts_but_binds_the_rest(client, service):
	args = {"surface": "builder", "page": "page-1", "revision": "r1"}
	asked = client.call("publish", **args)
	assert asked["guest_visible"] is True
	service.calls.append("a new course was added")
	client.confirmation.decide(asked["approval_id"], True)
	assert client.call("publish", approval_id=asked["approval_id"], **args)["status"] == "published"
	assert service.calls[-1] == ("publish", "page-1", "r1", "d1")


def test_dry_run_reaches_the_service(client, service):
	client.call("patch", surface="builder", page="p", revision="r1", ops=[{"op": "x"}], dry_run=True)
	assert service.calls == [("patch", "p", "r1", True)]


# --------------------------------------------------------------------- errors
def test_engine_errors_become_rows(client):
	from importlib import import_module

	contracts = import_module("huf.ai.deskai.contracts")
	text = "filters[0]: unknown field 'stat' on Task. Did you mean 'status'? Valid fields: name (ID), status (Status, now)"
	error = client.errors.translate(contracts.SchemaError([text, "Missing required parameter(s): doctype"]))
	assert error.errors == [
		{"path": "filters[0]", "code": "unknown_field", "message": "unknown field 'stat' on Task", "fix": "Use 'status'.",
			"allowed": ["name", "status"]},
		{"path": "spec", "code": "missing", "message": "Missing required parameter(s): doctype"},
	]


def test_structured_errors_and_codes_pass_through(client):
	from importlib import import_module

	contract = import_module("huf.ai.deskai.contracts").ContractError
	listed = contract("x")
	listed.errors = [{"path": "route", "code": "reserved_route", "message": "m", "fix": "f"}]
	assert client.errors.translate(listed).errors == listed.errors
	coded = contract("The page changed. Read it.")
	coded.code, coded.fix = "nothing_to_publish", "Read it."
	assert client.errors.translate(coded).payload() == {
		"code": "nothing_to_publish", "message": "The page changed.", "fix": "Read it.",
	}  # fmt: skip


def test_unexpected_errors_reveal_nothing(client):
	assert "secret" not in client.errors.translate(RuntimeError("secret path")).message
	assert client.errors.translate(client.site.PermissionError("secret")).code == "permission_denied"
	html = client.errors.translate(client.site.ValidationError("<b>Route</b> taken"))
	assert (html.code, html.message) == ("refused", "Route taken")
