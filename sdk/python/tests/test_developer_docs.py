"""Docs/examples must not drift from the committed OpenAPI snapshot."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SNAPSHOT = ROOT / "huf/api/v1/tests/openapi_snapshot.json"
BASE = "/huf/api/v1"


def _paths():
    return set(json.loads(SNAPSHOT.read_text())["paths"])


def _matches(path, spec_paths):
    norm = re.sub(r"(RUN_ID|<[a-z_]+>)", "{x}", path)
    pats = [re.sub(r"\{[^}]+\}", "{x}", p) for p in spec_paths]
    return norm in pats


def test_bruno_v1_requests_target_real_routes():
    spec = _paths()
    files = list((ROOT / "api-docs/bruno/huf_apis/v1").glob("*.yml"))
    assert len(files) >= 10
    for f in files:
        text = f.read_text()
        url = re.search(r"url: '\{\{BASE_URL\}\}(\S+)'", text).group(1)
        assert url.startswith(BASE)
        assert _matches(url, spec), f"{f.name}: {url} not in OpenAPI snapshot"
        assert "X-Huf-Api-Key" in text
        assert re.search(r"method: (GET|POST|PATCH|DELETE|PUT)", text)


def test_api_v1_doc_paths_exist():
    spec = _paths()
    text = (ROOT / "docs/developer/api-v1.md").read_text()
    for p in re.findall(r"`(/[a-z][^`\s]*)`", text):
        if p.startswith("/huf/api/v2"):
            continue
        full = p if p.startswith(BASE) else BASE + p
        full = full.rstrip("*").rstrip("/")
        if full.endswith("/*"):
            continue
        assert any(s == full or s.startswith(full + "/") for s in spec), f"{p} not in spec"


def test_all_planned_docs_exist_and_policy_stated():
    d = ROOT / "docs/developer"
    for n in ("quickstart", "cli", "sdk", "api-v1", "mcp-publishing"):
        assert (d / f"{n}.md").read_text().strip()
    policy = (d / "api-v1.md").read_text()
    assert "additive-only" in policy and "Deprecation" in policy and "Sunset" in policy


def test_release_workflow_gates_publish_on_tag_and_version():
    wf = (ROOT / ".github/workflows/sdk.yml").read_text()
    assert "startsWith(github.ref, 'refs/tags/sdk-')" in wf
    assert "id-token: write" in wf
    assert "_version.py" in wf
