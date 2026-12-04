import json
import frappe
from pathlib import Path
from dataclasses import dataclass, field
from typing import List

from .scanner import find_seed_dirs, get_integration_dirs, get_seed_files
from .loaders import (
    upsert_prompt,
    upsert_tool,
    upsert_knowledge,
    upsert_decision_policy,
    upsert_agent,
    upsert_trigger,
    upsert_event_alias,
)
from .apps_loader import upsert_huf_app

@dataclass
class SeedResult:
    app: str
    seeded: int
    skipped: int
    errors: List[str]
    skipped_records: List[dict] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

# Load order matters for dependency resolution.
# decision_policies load before agents so Agent.decision_bindings Link refs
# (policy) resolve on import; see huf/ai/app_seeding/loaders.py upsert_decision_policy.
# Apps load last so a manifest may later reference agents/capabilities
# seeded by the same provider app.
LOAD_ORDER = [
    ("event_aliases", upsert_event_alias),
    ("prompts", upsert_prompt),
    ("tools", upsert_tool),
    # Directory-based Integration Packages (T08-PR10); handled by _seed_integrations.
    ("integrations", None),
    ("knowledge", upsert_knowledge),
    ("decision_policies", upsert_decision_policy),
    ("agents", upsert_agent),
    ("triggers", upsert_trigger),
    ("apps", upsert_huf_app)
]

def _seed_integrations(app_name: str, huf_dir: Path, result: "SeedResult") -> None:
    """Install ``huf/integrations/<id>/`` packages shipped by an installed app (Trusted App).

    Inert unless ``huf_plugin_registry_enabled`` and ``huf_openapi_import_enabled`` are on.
    """
    from huf.ai.plugins import integration_package as ip

    dirs = get_integration_dirs(huf_dir)
    if not dirs or not ip.is_enabled():
        return
    for pkg in dirs:
        try:
            res = ip.install_from_app_dir(app_name, pkg)
            if res.get("skipped"):
                continue
            result.seeded += 1
            result.warnings.extend(f"{s['operation_id']}: {s['reason']}" for s in res.get("skipped_ops", []) or [])
        except Exception as e:
            result.skipped += 1
            result.errors.append(f"Failed to seed integration {pkg.name}: {e}")
            result.skipped_records.append(
                {"app": app_name, "file": f"huf/integrations/{pkg.name}", "record": pkg.name, "error": str(e), "missing_refs": []}
            )


def seed_app(app_name: str, huf_dir: Path) -> SeedResult:
    result = SeedResult(app=app_name, seeded=0, skipped=0, errors=[])

    frappe.flags.in_seeding = True
    try:
        for type_folder, loader_fn in LOAD_ORDER:
            if type_folder == "integrations":
                _seed_integrations(app_name, huf_dir, result)
                continue
            files = get_seed_files(huf_dir, type_folder)
            for file_path in files:
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        data = json.load(f)

                    source_file = f"huf/{type_folder}/{file_path.name}"

                    items = data if isinstance(data, list) else [data]
                    for item in items:
                        ok, error = loader_fn(item, app_name, source_file)

                        if ok:
                            result.seeded += 1
                            if isinstance(error, dict) and error.get("warnings"):
                                result.warnings.extend(error["warnings"])
                        else:
                            result.skipped += 1
                            # Use a fallback name if the key isn't standard across all types
                            item_name = item.get('name') or item.get('app_id') or item.get('title') or item.get('agent_name') or item.get('tool_name') or item.get('source_name') or item.get('policy_name') or file_path.name

                            if isinstance(error, dict) and error.get("reason") == "missing_refs":
                                missing_refs = error.get("missing_refs", [])
                                error_str = "Missing reference(s): " + ", ".join(missing_refs)
                            else:
                                missing_refs = []
                                error_str = str(error)

                            result.errors.append(f"Failed to seed {item_name}: {error_str}")

                            result.skipped_records.append({
                                "app": app_name,
                                "file": source_file,
                                "record": item_name,
                                "error": error_str,
                                "missing_refs": missing_refs,
                            })
                except Exception as e:
                    result.skipped += 1
                    result.errors.append(f"Error parsing {file_path.name}: {e}")
                    frappe.log_error(
                        title="App Seeding Error",
                        message=f"Error parsing seed file {file_path}: {e}",
                    )
    finally:
        frappe.flags.in_seeding = False

    return result

def seed_all() -> List[SeedResult]:
    """Scans all installed apps and seeds their HUF definitions."""
    results = []
    seed_dirs = find_seed_dirs()
    
    for app_name, huf_dir in seed_dirs.items():
        res = seed_app(app_name, huf_dir)
        results.append(res)
        
    return results

def on_app_installed(app_name):
    """Hook for after_app_install to immediately seed the new app."""
    try:
        app_path = frappe.get_app_path(app_name)
        huf_dir = Path(app_path) / "huf"
        if huf_dir.is_dir():
            # Tool Function rows must exist before agents link them.
            try:
                from huf.ai.tools.registry import sync_app_tools
                sync_app_tools(app_name)
            except Exception as e:
                frappe.log_error(title="App Seeding Error", message=f"sync_app_tools failed for {app_name}: {e}")
            res = seed_app(app_name, huf_dir)
            if res.errors:
                frappe.log_error(title="App Seeding", message=f"Seeding errors for {app_name}: {res.errors}")
    except Exception as e:
        frappe.log_error(title="App Seeding Error", message=f"Error in on_app_installed for {app_name}: {e}")

def on_migrate():
    """after_migrate hook: idempotently re-seed external apps.

    Admin edits to seed-owned fields are preserved (see loaders._upsert_doc).
    """
    try:
        from huf.ai.automation.event_alias import sync_hook_aliases
        sync_hook_aliases()
    except Exception as e:
        frappe.log_error(title="App Seeding Error", message=f"Error syncing hook event aliases: {e}")
    try:
        for res in seed_all():
            if res.errors:
                frappe.log_error(title="App Seeding", message=f"Seeding errors for {res.app}: {res.errors}")
    except Exception as e:
        frappe.log_error(title="App Seeding Error", message=f"Error in on_migrate: {e}")


@frappe.whitelist()
def seed_all_apps():
    """Whitelist endpoint to trigger manual sync from UI."""
    frappe.only_for("System Manager")
    
    results = seed_all()
    
    total_seeded = sum(r.seeded for r in results)
    total_skipped = sum(r.skipped for r in results)
    
    return {
        "status": "success",
        "message": f"Seeded {total_seeded} documents. Skipped {total_skipped}.",
        "results": [r.__dict__ for r in results]
    }
