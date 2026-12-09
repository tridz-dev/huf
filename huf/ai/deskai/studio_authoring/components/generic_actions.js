/* HUF_OWNED_COMPONENT_SOURCE:huf_generic_actions:v1 */

import { ref } from "vue"

const RUN = "huf.ai.deskai.studio_authoring.generic_actions.run_action"
const KINDS = new Set(["create_doc", "set_field", "transition"])

class ActionError extends Error {}

const DATE_FORMATS = new Set([
	"yyyy-mm-dd", "dd-mm-yyyy", "dd/mm/yyyy", "dd.mm.yyyy", "mm-dd-yyyy", "mm/dd/yyyy", "mm.dd.yyyy", "dd-mmm-yyyy",
])
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
const DATE_SETTINGS = "huf.ai.deskai.studio_authoring.generic_actions.display_settings"

function isoDate(date) {
	const pad = (n) => String(n).padStart(2, "0")
	return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

// ISO yyyy-mm-dd -> the site's date format (frappe.boot.sysdefaults.date_format).
function formatDate(iso, format) {
	const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || "")
	if (!match) return ""
	const [, y, m, d] = match
	const sep = format.includes("/") ? "/" : format.includes(".") ? "." : "-"
	if (format === "dd-mmm-yyyy") return `${d}-${MONTHS[+m - 1]}-${y}`
	return format.split(sep).map((part) => (part === "yyyy" ? y : part === "mm" ? m : d)).join(sep)
}

// Site-format text -> ISO yyyy-mm-dd, or "" when it is not a valid date.
function parseDate(text, format) {
	const value = String(text || "").trim()
	if (/^\d{4}-\d{2}-\d{2}$/.test(value) && format !== "yyyy-mm-dd") return validIso(value)
	const sep = format.includes("/") ? "/" : format.includes(".") ? "." : "-"
	const parts = value.split(sep)
	const order = format.split(sep)
	if (parts.length !== 3) return ""
	let y, m, d
	order.forEach((key, i) => {
		if (key === "yyyy") y = parts[i]
		else if (key === "mmm") m = String(MONTHS.findIndex((n) => n.toLowerCase() === parts[i].toLowerCase()) + 1)
		else if (key === "mm") m = parts[i]
		else d = parts[i]
	})
	if (!/^\d{4}$/.test(y || "") || !/^\d{1,2}$/.test(m || "") || !/^\d{1,2}$/.test(d || "")) return ""
	return validIso(`${y}-${m.padStart(2, "0")}-${d.padStart(2, "0")}`)
}

function validIso(iso) {
	const date = new Date(`${iso}T00:00:00`)
	return Number.isNaN(date.getTime()) || isoDate(date) !== iso ? "" : iso
}

async function siteDateFormat() {
	const boot = typeof window !== "undefined" ? window.frappe?.boot?.sysdefaults?.date_format : ""
	if (DATE_FORMATS.has(boot)) return boot
	try {
		const settings = await request({}, DATE_SETTINGS)
		if (DATE_FORMATS.has(settings?.date_format)) return settings.date_format
	} catch {
		// The site format is a display nicety; fall back to an unambiguous one.
	}
	return "yyyy-mm-dd"
}

async function request(args, method = RUN) {
	const csrfToken = window.csrf_token || window.frappe?.csrf_token
	const response = await fetch(`/api/method/${method}`, {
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
		const dateText = ref({})
		const dateFormat = ref("yyyy-mm-dd")
		if (props.kind === "create_doc" && (props.fields || []).some((f) => f.fieldtype === "Date")) {
			siteDateFormat().then((format) => {
				dateFormat.value = format
			})
		}
		const statusMessage = ref("")
		const isDate = (fieldname) => (props.fields || []).some((f) => f.fieldname === fieldname && f.fieldtype === "Date")
		const setValue = (fieldname, value) => {
			if (isDate(fieldname)) {
				dateText.value = { ...dateText.value, [fieldname]: value }
				value = parseDate(value, dateFormat.value)
			}
			values.value = { ...values.value, [fieldname]: value }
		}
		const fieldText = (item) => (item.fieldtype === "Date" ? dateText.value[item.fieldname] || "" : values.value[item.fieldname])
		const placeholderFor = (item) => (item.fieldtype === "Date" ? dateFormat.value : "")
		const inputType = (fieldtype) =>
			({ Datetime: "datetime-local", Int: "number", Float: "number", Currency: "number" })[fieldtype] || "text"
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
				const badDate = (props.fields || []).find((f) => f.fieldtype === "Date" && dateText.value[f.fieldname] && !values.value[f.fieldname])
				if (badDate) {
					statusMessage.value = `Enter ${badDate.label} as ${dateFormat.value}.`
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
				dateText.value = {}
				setTimeout(() => window.location?.reload?.(), 500)
			} catch (error) {
				statusMessage.value = error instanceof ActionError ? error.message : "The action could not be completed."
			}
		}
		return { open, values, dateText, dateFormat, fieldText, placeholderFor, statusMessage, setValue, inputType, selectOptions, submit }
	},
}
