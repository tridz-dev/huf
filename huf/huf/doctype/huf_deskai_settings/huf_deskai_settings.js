const API = "huf.ai.deskai.settings_api";
const EDITABLE_FIELDS = [
	"enabled",
	"default_agent",
	"allowed_actions",
	"max_approval_mode",
	"launcher_position",
	"launcher_style",
	"voice_enabled",
];

// One place for the user-visible approval mode words; the stored values stay ask / auto / full.
const APPROVAL_MODE_OPTIONS = [
	{ value: "ask", label: "Ask every time: every change shows an approval card" },
	{ value: "auto", label: "Auto-apply drafts: reversible changes (drafts, edits) apply automatically" },
	{ value: "full", label: "Auto-apply drafts and publishing: reversible and risky changes (including publishing) apply automatically" },
];

frappe.ui.form.on("Huf DeskAI Settings", {
	refresh(frm) {
		frm.disable_save();
		set_labels(frm);
		frm.page.set_primary_action(__("Save"), () => save_settings(frm));
		frm.add_custom_button(__("Open settings in Huf"), () => {
			window.location.href = "/huf/settings/deskai";
		}, __("DeskAI"));
		load_settings(frm);
	},
	...Object.fromEntries(EDITABLE_FIELDS.map((fieldname) => [fieldname, (frm) => {
		if (frm._deskai_revision && !frm._deskai_loading) {
			set_status(frm, __("You have unsaved changes."), "orange");
		}
	}])),
});

function set_labels(frm) {
	const fields = {
		enabled: ["DeskAI", "Allow the assistant launcher in Desk."],
		default_agent: ["Default assistant", "Used for new Desk conversations."],
		allowed_actions: ["Allowed actions", "Capabilities the assistant may propose, as a JSON list. Use studio_app_draft_create to allow creating unpublished Studio pages. Publishing still requires studio_publish_page and its own confirmation."],
		max_approval_mode: ["Highest approval mode", "Each user picks an approval mode per chat, up to this limit. Voice always asks, and restoring always asks."],
		launcher_position: ["Launcher location", "Choose which side holds the launcher."],
		launcher_style: ["Launcher style", "Choose how the launcher appears."],
		voice_enabled: ["Live voice", "Voice can only propose actions."],
	};
	Object.entries(fields).forEach(([fieldname, [label, description]]) => {
		frm.set_df_property(fieldname, "label", __(label));
		frm.set_df_property(fieldname, "description", __(description));
	});
	frm.set_df_property("max_approval_mode", "options", APPROVAL_MODE_OPTIONS.map(({ value, label }) => ({ value, label: __(label) })));
	frm.set_df_property("cutover_status", "label", __("Legacy launcher"));
}

async function load_settings(frm) {
	set_status(frm, __("Loading DeskAI settings…"), "blue");
	try {
		const response = await frappe.call({ method: `${API}.get_settings`, type: "GET" });
		apply_response(frm, response.message);
	} catch (error) {
		frm._deskai_revision = null;
		set_status(frm, error_message(error), "red");
		frm.add_custom_button(__("Reload settings"), () => load_settings(frm), __("DeskAI"));
	}
}

async function save_settings(frm) {
	if (frm._deskai_saving) return;
	if (!frm._deskai_revision) {
		set_status(frm, __("Settings could not be loaded. Reload before saving."), "red");
		return;
	}
	frm._deskai_saving = true;
	set_status(frm, __("Saving…"), "blue");
	try {
		const payload = {
			version: 1,
			expected_revision: frm._deskai_revision,
			settings: {
				version: 1,
				enabled: Boolean(frm.doc.enabled),
				default_agent: frm.doc.default_agent || null,
				allowed_actions: parse_actions(frm.doc.allowed_actions),
				launcher_position: frm.doc.launcher_position,
				launcher_style: frm.doc.launcher_style,
				voice_enabled: Boolean(frm.doc.voice_enabled),
				max_approval_mode: frm.doc.max_approval_mode || "ask",
			},
		};
		const response = await frappe.call({
			method: `${API}.save_settings`,
			type: "POST",
			args: { payload: JSON.stringify(payload) },
			freeze: true,
			freeze_message: __("Saving DeskAI settings…"),
		});
		apply_response(frm, response.message);
		set_status(frm, __("Settings saved."), "green");
	} catch (error) {
		const message = error_message(error);
		if (is_stale(error, message)) {
			set_status(frm, __("Settings changed elsewhere. Your edits are preserved; reload before saving again."), "orange");
			frm.add_custom_button(__("Reload settings"), () => load_settings(frm));
		} else {
			set_status(frm, __("Could not save settings. Your edits are preserved. {0}", [message]), "red");
		}
	} finally {
		frm._deskai_saving = false;
	}
}

function apply_response(frm, response) {
	if (!response || !response.settings || !response.revision) {
		throw new Error(__("The settings response was incomplete."));
	}
	frm._deskai_revision = response.revision;
	const settings = response.settings;
	frm._deskai_loading = true;
	EDITABLE_FIELDS.forEach((fieldname) => {
		const value = settings[fieldname];
		frm.doc[fieldname] = fieldname === "allowed_actions" ? JSON.stringify(value || [], null, 2) : value;
	});
	frm.doc.cutover_status = response.cutover_status || "Not Required";
	frm.refresh_fields();
	frm._deskai_loading = false;
	show_readiness(frm, settings.enabled, frm.doc.cutover_status);
}

function parse_actions(value) {
	if (Array.isArray(value)) return value;
	try {
		const parsed = JSON.parse(value || "[]");
		if (!Array.isArray(parsed)) throw new Error("Expected a list of actions.");
		return parsed;
	} catch (error) {
		throw new Error(__("Allowed actions must be a valid JSON list."));
	}
}

function show_readiness(frm, enabled, cutoverStatus) {
	let text = enabled ? __("DeskAI is enabled") : __("Launcher off");
	let color = enabled ? "green" : "blue";
	if (enabled && cutoverStatus === "Cutover Required") {
		text = __("Setup incomplete · the legacy launcher must be suppressed before DeskAI can start.");
		color = "orange";
	} else if (cutoverStatus === "Cutover Required") {
		text = __("Legacy launcher · cutover required. Huf stays inactive until suppression is verified.");
		color = "orange";
	} else if (cutoverStatus === "Suppression Verified") {
		text = enabled ? __("Ready · DeskAI") : __("Legacy launcher suppressed · launcher off");
	}
	set_status(frm, text, color);
}

function set_status(frm, text, color) {
	frm.dashboard.clear_headline();
	frm.dashboard.set_headline(`<span class="indicator ${color}">${frappe.utils.escape_html(text)}</span>`);
}

function error_message(error) {
	return error?.message || error?.exc || __("Check your access or connection, then try again.");
}

function is_stale(error, message) {
	return error?.exc_type === "TimestampMismatchError" || /stale revision/i.test(message);
}
