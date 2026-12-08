"""Configure the disposable Huf Library trial site and its synthetic operator."""
import json
import os
from pathlib import Path

import frappe
from frappe.utils.password import update_password

RUN = "20261208-library-huf-native-02"
BENCH = "/home/ubuntu/rts/frappe/benches/libraryhufnative02"
SITE = "libraryhufnative02.localhost"
SECRETS = Path(f"/home/ubuntu/rts/secrets/{RUN}")


def read_env(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key] = value.strip().strip("\"").strip("'")
    return values


def ensure_role() -> None:
    if not frappe.db.exists("Role", "Librarian"):
        frappe.get_doc({"doctype": "Role", "role_name": "Librarian", "desk_access": 1}).insert(
            ignore_permissions=True
        )


def ensure_operator(password: str) -> str:
    email = "librarian.librarytrial@example.invalid"
    if not frappe.db.exists("User", email):
        frappe.get_doc(
            {
                "doctype": "User",
                "email": email,
                "first_name": "Library Trial Staff",
                "user_type": "System User",
                "enabled": 1,
                "send_welcome_email": 0,
            }
        ).insert(ignore_permissions=True)
    user = frappe.get_doc("User", email)
    present = {row.role for row in user.roles}
    for role in ("Librarian", "Desk User"):
        if frappe.db.exists("Role", role) and role not in present:
            user.append("roles", {"role": role})
    user.save(ignore_permissions=True)
    update_password(email, password)
    return email


def configure_provider(api_key: str) -> None:
    provider = frappe.get_doc("AI Provider", "Google")
    provider.api_key = api_key
    provider.save(ignore_permissions=True)
    model_name = "gemini-4-carbon"
    if not frappe.db.exists("AI Model", model_name):
        frappe.get_doc(
            {
                "doctype": "AI Model",
                "provider": "Google",
                "model_name": model_name,
                "modalities": "Text",
            }
        ).insert(ignore_permissions=True)


def configure_deskai() -> None:
    agent_name = "Library Trial Assistant"
    if not frappe.db.exists("Agent", agent_name):
        frappe.get_doc(
            {
                "doctype": "Agent",
                "agent_name": agent_name,
                "provider": "Google",
                "model": "gemini-4-carbon",
                "agent_modality": "Text",
                "instructions": "Use the approved DeskAI tools to help staff complete their request. Describe proposed changes and wait for the visible approval control before claiming a write is complete.",
                "temperature": 0,
                "allow_chat": 1,
            }
        ).insert(ignore_permissions=True)
    from huf.ai.deskai.tools.declarations import attach_to_agent

    attach_to_agent(agent_name, authorized=True)
    settings = frappe.get_doc("Huf DeskAI Settings")
    settings.enabled = 1
    settings.default_agent = agent_name
    settings.allowed_actions = json.dumps(["app_blueprint_create", "navigate", "record_read"])
    settings.policy_generation = int(settings.policy_generation or 0) + 1
    settings.save(ignore_permissions=True)


def main() -> None:
    secret_values = {}
    for secret_file in SECRETS.glob("*.env"):
        secret_values.update(read_env(secret_file))
    password = secret_values["ADMIN_TEST_PASSWORD"]
    api_key = secret_values["GEMINI_API_KEY"]

    os.chdir(f"{BENCH}/sites")
    frappe.init(site=SITE)
    frappe.connect()
    frappe.set_user("Administrator")
    update_password("Administrator", password)
    ensure_role()
    operator = ensure_operator(password)
    configure_provider(api_key)
    configure_deskai()
    frappe.db.commit()

    counts = {
        "custom_doctypes": frappe.db.count("DocType", {"custom": 1}),
        "studio_apps": frappe.db.count("Studio App") if frappe.db.exists("DocType", "Studio App") else 0,
        "deskai_action_approvals": (
            frappe.db.count("DeskAI Action Approval")
            if frappe.db.exists("DocType", "DeskAI Action Approval")
            else 0
        ),
        "library_doctypes": sum(
            bool(frappe.db.exists("DocType", name))
            for name in ("Book", "Borrower", "Book Loan")
        ),
    }
    print(json.dumps({"site": SITE, "operator": operator, "role": "Librarian", "counts": counts}))
    frappe.destroy()


if __name__ == "__main__":
    main()
