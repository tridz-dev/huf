from . import __version__ as app_version

app_name = "huf"
app_title = "Huf"
app_publisher = "Tridz Technologies Pvt Ltd"
app_description = "Build and run smart AI agents with tools, chat, and automation directly in the Frappe ecosystem."
app_email = "info@tridz.com"
app_license = "AGPL-3.0-only"
source_link = "https://github.com/tridz-dev/huf.git"
app_logo_url="/assets/huf/Images/huf.png"
app_url="/huf"

from huf.hooks_decision import *  # noqa: F401,F403
from huf.hooks_decision import huf_decision_backends

# A STOP keyword (existing ``huf_gateway_opt_out`` notify hook) also exits the sender from every flow.
huf_gateway_opt_out = ["huf.ai.flow.runs.member.exit_on_opt_out"]
# Channel outbox (H-W2-15): mirror provider delivery status onto the queued flow send.
huf_gateway_delivery_status = ["huf.ai.channels.outbound.outbox.on_delivery_status", "huf.ai.events.producers.on_delivery_status"]

# Template status hook: dotted paths of ``fn(template, event, payload_masked)``, called after a
# WhatsApp template status/quality/category webhook is stored. Errors are logged, never raised.
huf_template_status_changed = ["huf.ai.events.producers.on_template_status"]

# Plug-in points (huf.ai.channels.templates.lookup, huf.api.v1.extensions); WhatsApp registers one module for both.
huf_template_lookup = ["huf.ai.whatsapp.extension"]
huf_api_v1_routes = ["huf.ai.whatsapp.extension"]

# Each item in the list will be shown as an app in the apps page
add_to_apps_screen = [
	{
		"name": "huf",
		"logo": app_logo_url,
		"title": "Huf",
		"route": app_url,
		"has_permission": "huf.permissions.check_app_permission"
	}
]

# Includes in <head>
# ------------------

def _versioned(path):
	"""Append ?v=<content hash> to a /assets/huf path so a changed DeskAI file is a new URL.

	Desk loads these unhashed files straight from /assets. The static server answers a conditional
	request with 304 whenever the browser's cached Last-Modified is not older than the file, so a
	browser that once held a newer-stamped build keeps the old script after a deploy. A content hash
	in the URL makes every change a cache miss.
	"""
	import hashlib
	import os

	rel = path.split("?", 1)[0].removeprefix("/assets/huf/")
	try:
		with open(os.path.join(os.path.dirname(__file__), "public", rel), "rb") as f:
			return f"{path}?v={hashlib.sha1(f.read()).hexdigest()[:10]}"
	except OSError:
		return path

app_include_css = [
	_versioned("/assets/huf/css/huf_deskai.bundle.css"),
	_versioned("/assets/huf/css/deskai_layout.css"),
	_versioned("/assets/huf/css/deskai_launcher.css"),
	_versioned("/assets/huf/css/deskai_picker.css"),
	_versioned("/assets/huf/css/deskai_composer.css"),
	_versioned("/assets/huf/css/deskai_history.css"),
	_versioned("/assets/huf/css/deskai_result.css"),
	_versioned("/assets/huf/css/deskai_header.css"),
	_versioned("/assets/huf/css/deskai_status.css"),
	_versioned("/assets/huf/css/huf_generated_workspace.css"),
]
app_include_js = [
	_versioned("/assets/huf/js/deskai/layout_modes.js"),
	_versioned("/assets/huf/js/deskai/launcher_icon.js"),
	_versioned("/assets/huf/js/deskai/element_refs.js"),
	_versioned("/assets/huf/js/deskai/element_picker.js"),
	_versioned("/assets/huf/js/deskai/dialog_watcher.js"),
	_versioned("/assets/huf/js/deskai/history_panel.js"),
	_versioned("/assets/huf/js/deskai/activity.js"),
	_versioned("/assets/huf/js/deskai/steer_client.js"),
	_versioned("/assets/huf/js/deskai/render_loader.js"),
	_versioned("/assets/huf/js/deskai/result_card.js"),
	_versioned("/assets/huf/js/huf_deskai.bundle.js"),
	_versioned("/assets/huf/js/huf_primary_action_guard.js"),
	_versioned("/assets/huf/js/huf_generated_workspace.js"),
]
boot_session = "huf.ai.deskai.runtime_api.add_boot_info"
# Apps may add `deskai_agent_resolvers = ["app.module.fn"]`: fn(context, user, default_agent) -> agent name or None
# picks the DeskAI assistant per Desk context (e.g. the app's own assistant on its pages). See runtime_api.resolve_agent.

# Legacy DeskAI launcher suppression (the legacy widget gates itself on this endpoint).
override_whitelisted_methods = {"frappe.client.get_single_value": "huf.ai.deskai.suppression.get_single_value"}

# Home Pages
# ----------
website_route_rules = [
    {"from_route": "/huf/sw.js", "to_route": "huf/sw.js"},
    {"from_route": "/huf/manifest.json", "to_route": "huf/manifest.json"},
    {"from_route": "/huf/stream/ping", "to_route": "huf/stream/ping"},
    {"from_route": "/huf/stream/<path:agent_name>", "to_route": "huf/stream"},
    {"from_route": "/huf/stream", "to_route": "huf/stream"},

    # Public developer API (v1) routes must come before the catch-all /huf route
    {"from_route": "/huf/api/v1", "to_route": "huf/api/v1"},
    {"from_route": "/huf/api/v1/<path:endpoint>", "to_route": "huf/api/v1"},

    # Public/guest App routing (Phase 9b, D.9) — must come before the
    # catch-all /huf/<path:app_path> route below.
    {"from_route": "/huf/apps/<path:app_alias>", "to_route": "huf/apps"},

    # Docs routes must come before the catch-all /huf route
    {"from_route": "/huf/docs", "to_route": "huf/docs"},
    {
        "from_route": "/huf/docs/<path:app_path>",
        "to_route": "huf/docs/<path:app_path>"
    },
    {"from_route": "/mcp-oauth-callback", "to_route": "mcp_oauth_callback"},
    {"from_route": "/huf", "to_route": "huf"},
    {"from_route": "/huf/<path:app_path>", "to_route": "huf"},
]

# Register custom page renderer for SSE streaming and docs
page_renderer = [
    "huf.ai.agent.stream_renderer.AgentStreamRenderer",
    "huf.ai.app_public_renderer.HufAppPublicRenderer",
    "huf.api.v1.router.ApiV1Router",
    # Per-app www/ template registry (Phase 2, HufAppDeskPortalDelivery):
    # matches a provider app's declared `route` against the HUF App registry
    # rather than a static website_route_rules entry, so it must be tried
    # before Frappe's built-in TemplatePage/StaticPage/etc (which would
    # otherwise 404 first since no template exists under huf/www/ for these
    # routes). Ordered last among HUF's own renderers since it's the most
    # general (any route, not a fixed prefix like /huf/apps/... above).
    "huf.ai.app_portal_renderer.HufAppPortalRenderer",
]

# Installation
# ------------

after_install = "huf.install.after_install"
after_app_install = [
    "huf.install.setup_desktop_icon_as_workspace",
    "huf.install.on_app_installed_ensure_whatsapp_fields",
    "huf.ai.app_seeding.seeder.on_app_installed",
    "huf.ai.skills.hooks.sync_app_skills",
    "huf.ai.plugins.lifecycle.sync_app_plugins",
    "huf.ai.flow.app_scope.docperms.sync_app_flow_docperms",
]
after_migrate = [
    "huf.install.after_migrate",
    "huf.ai.app_seeding.seeder.on_migrate",
    "huf.ai.skills.hooks.sync_app_skills",
    "huf.install.seed_voice_engines",
    "huf.ai.channels.run_as.ensure_all_audit_fields",
    "huf.ai.flow.app_scope.docperms.sync_app_flow_docperms",
    "huf.ai.plugins.lifecycle.sync_app_plugins",
    "huf.patches.v1.migrate_deskai_settings.execute",
    "huf.huf.deskai_default_skills.after_migrate",
    "huf.ai.deskai.suppression.after_migrate",
    "huf.ai.deskai.tools.declarations.after_migrate",
]

# Uninstallation
# ------------

after_uninstall = [
    "huf.ai.tools.registry.sync_app_tools",
    "huf.ai.skills.hooks.sync_app_skills",
]

after_app_uninstall = [
    "huf.ai.plugins.lifecycle.on_app_uninstalled",
    "huf.ai.app_seeding.apps_loader.on_app_uninstalled",
]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# Permission maps live in huf/hooks_permissions.py; re-exported here because Frappe reads module attributes.
from huf.hooks_permissions import has_permission, permission_query_conditions

# DocType Class
# ---------------
# Override standard doctype classes

# Huf-owned WhatsApp templates must not be re-pushed or deleted on Meta by a Desk save/delete
# (frappe_whatsapp's controller runs before doc_events hooks). Resolves lazily, and only when that
# doctype exists, so sites without the optional connector app are unaffected.
override_doctype_class = {
	"WhatsApp Templates": "huf.ai.gateway_adapters.whatsapp_template_guard.GuardedWhatsAppTemplates",
}

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"Studio App": {"on_trash": "huf.ai.deskai.studio_authoring.generic_actions.on_studio_app_trash"},
	"Builder Page": {"on_trash": "huf.ai.deskai.builder_authoring.store.provenance.on_builder_page_trash"},
	"Loan": {
		"validate": "huf.ai.deskai.studio_authoring.lending_lifecycle.validate_loan",
		"on_trash": "huf.ai.deskai.studio_authoring.lending_lifecycle.guard_loan_deletion",
	},
    "*": {
        "validate": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations"],
        "before_insert": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations"],
        "after_insert": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations", "huf.ai.flow.triggers.run_doc_event_flows", "huf.ai.automation.event_alias.dispatch_doc_event"],
        "before_save": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations"],
        "after_save": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations"],
        "before_submit": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations"],
        "after_submit": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations"],
        "before_cancel": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations"],
        "on_cancel": ["huf.ai.flow.triggers.run_doc_event_flows", "huf.ai.automation.event_alias.dispatch_doc_event"],
        "on_submit": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations", "huf.ai.flow.triggers.run_doc_event_flows", "huf.ai.automation.event_alias.dispatch_doc_event"],
        "on_update": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations", "huf.ai.flow.triggers.run_doc_event_flows", "huf.ai.automation.event_alias.dispatch_doc_event"],
        "before_rename": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations"],
        "after_rename": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations"],
        "on_trash": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations", "huf.ai.flow.triggers.run_doc_event_flows", "huf.ai.automation.event_alias.dispatch_doc_event"],
        "after_delete": ["huf.ai.agent.hooks.run_hooked_agents", "huf.ai.automation.hooks.run_hooked_automations", "huf.ai.automation.event_alias.dispatch_doc_event"],
    },
    "HD Ticket": {
        "before_insert": ["huf.ai.channels.run_as.stamp_audit"],
        "on_update": "huf.ai.channels.adapters.helpdesk.on_ticket_update",
    },
    "CRM Lead": {"before_insert": ["huf.ai.channels.run_as.stamp_audit"]},
    "Sales Order": {"before_insert": ["huf.ai.channels.run_as.stamp_audit"]},
    "Contact": {"before_insert": ["huf.ai.channels.run_as.stamp_audit"]},
    "ToDo": {"before_insert": ["huf.ai.channels.run_as.stamp_audit"]},
    "Communication": {
        "after_insert": [
            "huf.ai.gateway_adapters.email.on_communication_inserted",
            "huf.ai.channels.handoff_hooks.communication_after_insert",
        ],
    },
    "WhatsApp Templates": {
        "before_validate": "huf.ai.gateway_adapters.whatsapp_template_guard.guard_template_write",
        "validate": "huf.ai.gateway_adapters.whatsapp_template_guard.guard_template_write",
        "before_save": "huf.ai.gateway_adapters.whatsapp_template_guard.guard_template_write",
        "on_trash": "huf.ai.gateway_adapters.whatsapp_template_guard.guard_template_write",
    },
    "User": {
        # sync first: it reads the roles on the saved doc, which the default grant writes behind its back
        "on_update": [
            "huf.huf.doctype.huf_user_role.huf_user_role.sync_from_frappe_user",
            "huf.huf.doctype.huf_user_role.huf_user_role.grant_default_huf_roles", "huf.ai.service_access.capability_cache.bust_user",
            # an owner who is disabled or loses a role must stop triggering document-event flows now
            "huf.ai.flow.triggers.clear_trigger_cache",
        ],
        "on_trash": ["huf.ai.flow.triggers.clear_trigger_cache", "huf.ai.service_access.capability_cache.bust_user"],
    },
    "Has Role": {"after_insert": ["huf.ai.flow.triggers.clear_trigger_cache", "huf.ai.service_access.capability_cache.bust_has_role_user"], "on_trash": ["huf.ai.flow.triggers.clear_trigger_cache", "huf.ai.service_access.capability_cache.bust_has_role_user"]},
    "Telegram Admin Binding": {
        "on_update": "huf.ai.telegram_web_access_enforce.on_binding_update",
        "on_trash": "huf.ai.telegram_web_access_enforce.on_binding_trash",
    },
    "Agent Flow Run": {
        "on_update": "huf.ai.gateways.flow_reply.on_flow_run_update",
    },
    "Flow Definition": {"after_insert": "huf.ai.flow.triggers.clear_trigger_cache", "on_update": "huf.ai.flow.triggers.clear_trigger_cache", "on_trash": "huf.ai.flow.triggers.clear_trigger_cache"},
    "Agent Execution Approval": {
        "after_insert": [
            "huf.ai.gateways.approvals.on_approval_inserted",
            "huf.ai.gateways.teams.actions.on_approval_inserted",
        ],
    },
    "Agent Trigger": {
        "after_insert": ["huf.ai.agent.hooks.clear_doc_event_agents_cache", "huf.ai.automation.hooks.clear_doc_event_automation_cache"],
        "on_update": ["huf.ai.agent.hooks.clear_doc_event_agents_cache", "huf.ai.automation.hooks.clear_doc_event_automation_cache"],
        "on_trash": ["huf.ai.agent.hooks.clear_doc_event_agents_cache", "huf.ai.automation.hooks.clear_doc_event_automation_cache"],
    },
    "Automation Trigger": {
        "after_insert": "huf.ai.automation.hooks.clear_doc_event_automation_cache",
        "on_update": "huf.ai.automation.hooks.clear_doc_event_automation_cache",
        "on_trash": "huf.ai.automation.hooks.clear_doc_event_automation_cache",
    },
    "AI Provider": {"on_update": ["huf.ai.app_seeding.hub_orchestrator.on_ai_provider_update", "huf.ai.decision.ops.deployment_loader.invalidate_deployment_chain_cache"], "on_trash": "huf.ai.decision.ops.deployment_loader.invalidate_deployment_chain_cache"},
    "AI Model": {"on_update": "huf.ai.decision.ops.deployment_loader.invalidate_deployment_chain_cache", "on_trash": "huf.ai.decision.ops.deployment_loader.invalidate_deployment_chain_cache"},
    "Decision Deployment": {"on_update": "huf.ai.decision.ops.deployment_loader.invalidate_deployment_chain_cache", "on_trash": "huf.ai.decision.ops.deployment_loader.invalidate_deployment_chain_cache"},
    "Knowledge Source": {
        "after_insert": "huf.ai.knowledge.hooks.on_knowledge_source_created",
        "on_update": "huf.ai.knowledge.hooks.on_knowledge_source_updated",
    },
    "Knowledge Input": {
        "on_trash": "huf.ai.knowledge.hooks.on_knowledge_input_deleted",
    },
    "File": {
        "after_insert": "huf.ai.handlers.ocr_local.process_file_upload",
    },
    "Agent Message": {
        "after_insert": "huf.ai.artifact_extraction.on_agent_message_change",
        "on_update": "huf.ai.artifact_extraction.on_agent_message_change",
    },
}

# Scheduled Tasks
# ---------------

scheduler_events = {
    "all": [
        "huf.ai.agent.scheduler.run_scheduled_agents",
        "huf.ai.automation.scheduler.run_due_automations"
    ],
    "daily": [
        "huf.ai.whatsapp.whatsapp_phone_health.refresh_all_gateways",
        "huf.ai.knowledge.maintenance.cleanup_orphaned_files",
        "huf.ai.telegram_admin.send_daily_digests",
        "huf.ai.knowledge.maintenance.optimize_indexes",
        "huf.ai.knowledge.ingestion.direct.resync_due_urls",
        "huf.ai.memory_tools.expire_stale_memory_records",
        "huf.ai.agent.chat.purge_trashed_conversations",
        "huf.ai.agent.agent_form_api.purge_draft_test_records",
        "huf.ai.context_artifacts.purge_expired_context_artifacts",
        "huf.ai.gateway_service.purge_old_rejected_gateway_events",
        "huf.ai.whatsapp.inbound_detail.purge_expired",
        "huf.ai.gateway_service.cleanup_stale_access_entries",
        "huf.ai.flow.state.purge_expired",
        "huf.ai.observability.retention.prune_trace_spans",
        "huf.ai.flow.runs.member.purge_inactive",
        "huf.ai.flow.policy.frequency_cap.purge_expired",
        "huf.ai.flow.code_node.purge_scratch",  # leftover Execute-code scratch folders (killed workers)
        "huf.ai.whatsapp.send_keys.purge_expired",
        "huf.ai.secrets.purge_expired",
        "huf.ai.channels.commerce.catalog.sync_all_catalogs",
        "huf.ai.channels.tools.lms.send_lesson_reminders",
        # Step 3: mark expired Agent Execution Results and delete payload files.
        "huf.ai.results.policy.expire_stale_results",
        "huf.ai.price_sync.sync_all_prices",
        "huf.ai.billing.sync.sync_all_accounts",  # no-op unless Agent Settings enable_billing_reconciliation
    ],
    "cron": {
        "*/1 * * * *": [
            "huf.ai.orchestration.scheduler.process_orchestrations",
            "huf.ai.agent.integration.recover_stalled_agent_runs",
            "huf.ai.subscription.auth_service.sweep_expired_auth_challenges",
            "huf.ai.gateways.teams.outbox.retry_due",
            "huf.ai.channels.outbound.outbox.retry_due",  # flow sends: backoff passed, or a worker died mid-delivery
            "huf.ai.flow.triggers.run_due_schedule_flows",
            "huf.ai.flow.triggers.expire_due_approvals",
            "huf.ai.flow.runs.park.wake_due_waits",
            "huf.ai.flow.code_node.sweep_code_waits",  # runs parked on Execute code: continue finished, give up lost
            "huf.ai.knowledge.bulk_recovery.recover_stalled_ingestions",  # bulk ingestion safety net
            "huf.ai.runtime.runners.mark_offline_runners",  # T01-PR7: runners that stopped heartbeating
        ],
        "*/10 * * * *": [
            "huf.ai.gateway_service.reap_stuck_gateway_events",
        ],
        "*/5 * * * *": [
            "huf.ai.agent.run_analytics.refresh_rollups",
            # Safety net: fail runs orphaned in 'Started' (stale > huf_stale_run_minutes (15) / huf_stale_run_minutes_background (60, non-stream)).
            "huf.ai.run_control.sweep_stale_runs",
            "huf.ai.whatsapp.broadcast.stale.resume_stale",
            # Flow Runs whose worker stopped (Queued/Running with no change for 30 min) -> Failed.
            "huf.ai.flow.engine.sweep_stale_runs",
            "huf.ai.external.bridge.sessions.expire_stale_leases",
            "huf.ai.external.bridge.approvals.expire_pending_approvals",
            "huf.ai.whatsapp.broadcast.schedule.start_due",
            "huf.ai.whatsapp.broadcast.status.sweep_pending",
        ],
        "*/15 * * * *": [
            "huf.ai.batch_poll.poll_pending_batch_jobs",
        ],
        "*/30 * * * *": [
            # Fail runs left 'Queued' longer than huf_stale_queued_hours (24) with no live drain lock.
            "huf.ai.run_control.sweep_dead_queued_runs",
        ]
    },
    "hourly": [
        "huf.ai.evals.scheduler.run_due_schedules",
        "huf.ai.tool_confirmation.sweep_expired",
        "huf.ai.channels.commerce.cart_recovery.run_cart_recovery",
        "huf.ai.mcp_client.auto_sync_mcp_server_tools",
        "huf.ai.mcp_oauth.auto_refresh_oauth_tokens",
        "huf.ai.meetings.meeting_recording.cleanup_stale_recordings",
        "huf.ai.meetings.meeting_recording.recover_stuck_uploaded_chunks"
    ]
}

# >>> H-W5-05 AI memory retention (site config huf_ai_memory_retention_days; unset keeps everything)
scheduler_events["daily"].append("huf.ai.memory.purge.purge_expired_memory")
scheduler_events["daily"].append("huf.huf.doctype.huf_device_login.huf_device_login.purge_expired")
# <<< H-W5-05
scheduler_events["all"].append("huf.ai.observability.otel_export.enqueue_export")  # no-op unless otel_enabled
scheduler_events["all"].append("huf.ai.deskai.action_claims.expire_pending")  # Pending approvals past expiry -> Expired
scheduler_events["all"].append("huf.ai.resilience.delayed_jobs.scheduler_release")  # backstop for delayed jobs if their tick was lost
scheduler_events["daily"].append("huf.ai.runtime.snapshots.purge_expired_snapshots")  # workspace snapshot retention
scheduler_events["daily"].append("huf.ai.events.retention.purge_expired")  # Huf Event outbox, 30 days by default
scheduler_events["daily"].append("huf.ai.agent.chat_guards.lifecycle.auto_archive_inactive_conversations")  # Agent.auto_archive_after_days

# Testing
# -------

before_tests = "huf.testing.before_tests.before_tests"

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# Knowledge Source deletion removes these itself (after_delete); they must not block it.
ignore_links_on_delete = ["Knowledge Input", "Knowledge Ingestion", "Knowledge Retrieval Log"]

# Request Events
# ----------------
before_request = [
	"huf.ai.telegram_web_access_enforce.enforce",
	# Test-only: inert unless site_config huf_e2e_mock_llm is set (huf/testing/chat_e2e/mock_llm.py).
	"huf.testing.chat_e2e.mock_llm.install_if_enabled",
]
after_request = ["huf.api.v1.framework_errors.envelope_framework_errors", "huf.ai.external.oauth.add_auth_challenge"]

# Job Events
# ----------
before_job = ["huf.testing.chat_e2e.mock_llm.install_if_enabled"]
after_job = ["huf.ai.resilience.delayed_jobs.release_after_job"]  # release delayed jobs that are due (never holds a worker)

# User Data Protection
# --------------------

# Authentication and authorization
# --------------------------------

auth_hooks = [
	"huf.ai.gateway_webhook.exempt_gateway_webhook_auth"
]

# Flow Engine Tools
# -----------------
# Register flow tools so agents can interact with flows

fixtures = [
    {
        "dt": "Custom HTML Block",
        "filters": [
            ["name", "=", "Huf"]
        ]
    }
]

# Integration Tools Hook
# ----------------------
# Register all external integration tools (Slack, GitHub, etc.)
# The huf.ai.tools.registry.sync_discovered_tools() function reads this hook
to_sync_tools = "huf.ai.tools.registry.sync_discovered_tools"

# Register integration tools from _registry
huf_tools = [
    "huf.ai.tools._registry.ALL_INTEGRATION_TOOLS",
    "huf.ai.tools.gateways.reply.GATEWAY_REPLY_TOOLS",
    "huf.ai.tools.gateways.send.GATEWAY_SEND_TOOLS",
    "huf.ai.tools.gateways.handoff.GATEWAY_HANDOFF_TOOLS",
    "huf.ai.tools.messaging.whatsapp_broadcast_tools.WHATSAPP_BROADCAST_TOOLS",
    "huf.ai.deskai.tools.declarations.DESKAI_TOOLS",
]

# App-shipped runtime skills: {skill_name, function_path -> SKILL.md manifest},
# upserted as "App Provided" Skills by huf.ai.skills.hooks.sync_app_skills.
huf_skills = [
    {"skill_name": "huf_knowledge_skill", "function_path": "huf.ai.skills.builtin_knowledge.get_knowledge_skill_manifest"},
    {"skill_name": "huf_studio", "function_path": "huf.ai.skills.builtin_studio.get_studio_skill_manifest"},
    {"skill_name": "huf_builder", "function_path": "huf.ai.skills.builtin.builder.get_builder_skill_manifest"},
    {"skill_name": "huf_page_authoring", "function_path": "huf.ai.external.pages.skill.get_page_authoring_skill_manifest"},
]

# Extra knowledge backends for the registry in huf.ai.knowledge.backends (built-in keys cannot be overridden).
# Built-in registry keys (including couchbase, which needs the optional "couchbase" extra) live in
# _BUILTIN_BACKENDS; only backends registered through this hook belong here.
huf_knowledge_backends = {
    "redis": "huf.ai.knowledge.backends.redis_backend.RedisBackend",
}

# Extra rerankers / pipeline stages / chunkers: {key: dotted path} (built-in keys cannot be overridden).
huf_knowledge_rerankers = {}
huf_knowledge_pipeline_stages = {}
huf_knowledge_chunkers = {}

# Voice Engines Hook: extra voice engines for the hook-based registry (huf.ai.voice), engine_key -> dotted path to a
# VoiceEngine subclass. Built-in engine keys cannot be overridden by a hook; built-ins land later, so this starts empty.
huf_voice_engines = {}

# PR3 Jev semantic adapter; provider transport is injected by deployment resolution.
# "jev_system_one" is the canonical adapter_id seeded on the Jev family (T1.12); "system_one"
# is a provider-neutral alias to the same class for future non-Jev deployments.
huf_decision_backends.update({
    "jev_system_one": "huf.ai.decision.backends.jev.SystemOneBackend",
    "system_one": "huf.ai.decision.backends.jev.SystemOneBackend",
    "structured_llm": "huf.ai.decision.backends.structured.StructuredLLMBackend",
    "local_rules": "huf.ai.decision.backends.local.LocalRulesBackend",
    "classifier": "huf.ai.decision.backends.classifier.ClassifierBackend",
    "similarity": "huf.ai.decision.backends.similarity.SimilarityBackend",
})

# Pre-send guard chain (huf.ai.channels.outbound.guard): app steps after Huf's built-in ones. While a conversation is
# handed to a person (``handoff`` flow node), no automated send reaches that contact on that gateway.
huf_pre_send_hooks = ["huf.ai.flow.nodes.handoff.handed_off_guard"]

# Flow trace reason codes Huf adds through its own hook (huf.ai.flow.support.reason_codes).
huf_flow_reason_codes = ["handed_off"]

# Frappe Builder editor tab: project huf/builder_plugin, build public/builder_plugins/builder_plugin.
builder_plugins = ["builder_plugin"]
