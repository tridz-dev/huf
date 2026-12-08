/* HUF_OWNED_COMPONENT_SOURCE:huf_generic_actions:v1 */

import { ref } from "vue"

const RUN = "huf.ai.deskai.studio_authoring.generic_actions.run_action"
const KINDS = new Set(["create_doc", "set_field", "transition"])

class ActionError extends Error {}

async function request(args) {
	const csrfToken = window.csrf_token || window.frappe?.csrf_token
	const response = await fetch(`/api/method/${RUN}`, {
		method: "POST",
		credentials: "same-origin",
		headers: {
			"Content-Type": "application/json",
			...(csrfToken ? { "X-Frappe-CSRF-Token": csrfToken } : {}),
		},
		body: JSON.stringify(args),
	})
	const body = await response.json()
	if (!response.ok) throw new ActionError(errorMessage(body, response.status))
	return body.message
}

function errorMessage(body, status) {
	if ((status === 417 || status === 403) && typeof body?._server_messages === "string") {
		try {
			const first = JSON.parse(body._server_messages)[0]
			const entry = typeof first === "string" ? JSON.parse(first) : first
			const text = String(entry?.message || "").replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim()
			if (text) return text
		} catch {
			// fall through to the generic message
		}
	}
	return status === 403 ? "You do not have permission to do this." : `Request failed (${status})`
}

export default {
	props: {
		app: { type: String, required: true },
		action: { type: String, required: true },
		kind: { type: String, required: true },
		label: { type: String, required: false, default: "" },
		trigger: { type: String, required: false, default: "" },
		variant: { type: String, required: false, default: "solid" },
		fields: { type: Array, required: false, default: () => [] },
		row: { type: String, required: false, default: "" },
	},
	setup(props) {
		if (!KINDS.has(props.kind)) throw new Error("Unsupported Huf generic action")
		if (props.kind !== "create_doc" && !props.row) throw new Error("Row actions need a record")
		const open = ref(false)
		const values = ref({})
		const statusMessage = ref("")
		const setValue = (fieldname, value) => {
			values.value = { ...values.value, [fieldname]: value }
		}
		const inputType = (fieldtype) =>
			({ Date: "date", Datetime: "datetime-local", Int: "number", Float: "number", Currency: "number" })[fieldtype] || "text"
		const selectOptions = (options) =>
			String(options || "").split("\n").filter(Boolean).map((value) => ({ label: value, value }))
		const submit = async () => {
			const args = { app: props.app, action: props.action }
			if (props.kind === "create_doc") {
				const missing = (props.fields || []).find(
					(field) => field.reqd && (values.value[field.fieldname] === undefined || values.value[field.fieldname] === ""),
				)
				if (missing) {
					statusMessage.value = `${missing.label} is required.`
					return
				}
				args.values = values.value
			} else {
				args.name = props.row
			}
			try {
				await request(args)
				statusMessage.value = "Done."
				open.value = false
				values.value = {}
				setTimeout(() => window.location?.reload?.(), 500)
			} catch (error) {
				statusMessage.value = error instanceof ActionError ? error.message : "The action could not be completed."
			}
		}
		return { open, values, statusMessage, setValue, inputType, selectOptions, submit }
	},
}
