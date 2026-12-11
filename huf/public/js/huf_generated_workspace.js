/* Marks Desk pages that belong to a workspace written by Huf's app builder with
 * body.huf-generated-workspace, so css/huf_generated_workspace.css can polish only those.
 * The names come from boot (frappe.boot.huf_generated_workspaces); nothing else in Desk is touched. */
(function (root) {
	"use strict";
	var CLASS = "huf-generated-workspace";

	function slug(text) {
		return String(text).trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
	}

	function isGeneratedRoute(route, names) {
		var parts = (route || []).map(function (p) { return slug(decodeURIComponent(String(p))); });
		if (!parts.length || !names || !names.length) return false;
		var slugs = names.map(slug);
		if (parts.length === 1 && parts[0] === "") return false;
		return slugs.indexOf(parts[parts.length - 1]) !== -1 && (parts.length === 1 || parts[0] === "workspace");
	}

	function currentRoute() {
		var path = root.location.pathname.replace(/^\/(desk|app)\/?/, "");
		return path.split("/").filter(Boolean);
	}

	// Display casing for the workspace title in the breadcrumb (the stored title and route are unchanged).
	function sentence(text) {
		return text.split(/\s+/).map(function (w, i) {
			var keep = (w.length > 1 && w === w.toUpperCase() && /[A-Z]/.test(w)) || /\d/.test(w);
			w = keep ? w : w.toLowerCase();
			return i === 0 ? w.charAt(0).toUpperCase() + w.slice(1) : w;
		}).join(" ");
	}

	function plural(text) {
		var i = text.lastIndexOf(" ") + 1, head = text.slice(0, i), w = text.slice(i), low = w.toLowerCase();
		if (/(s|x|z|ch|sh)$/.test(low)) return text + (/s$/.test(low) ? "" : "es");
		if (/[^aeiou]y$/.test(low)) return head + w.slice(0, -1) + "ies";
		return text + "s";
	}

	function casing() {
		var body = root.document.body;
		if (!body.classList.contains(CLASS)) return;
		body.querySelectorAll(".es-breadcrumbs__label, .body-sidebar .sidebar-item-label").forEach(function (el) {
			var t = el.textContent.trim();
			if (!t || el.children.length) return;
			var a = el.closest && el.closest("a.item-anchor");
			var out = sentence(t);
			if (a && a.getAttribute("data-link-type") === "DocType") out = plural(out);
			if (t !== out) el.textContent = out;
		});
	}

	function sync() {
		var body = root.document && root.document.body;
		if (!body) return;
		var names = (root.frappe && root.frappe.boot && root.frappe.boot.huf_generated_workspaces) || [];
		body.classList.toggle(CLASS, isGeneratedRoute(currentRoute(), names));
		casing();
	}

	function install() {
		sync();
		if (root.frappe && root.frappe.router && root.frappe.router.on) root.frappe.router.on("change", sync);
		if (root.MutationObserver) {
			var pending = false;
			new root.MutationObserver(function () {
				if (pending || !root.document.body.classList.contains(CLASS)) return;
				pending = true;
				setTimeout(function () { pending = false; casing(); }, 50);
			}).observe(root.document.body, { childList: true, subtree: true });
		}
		root.addEventListener("popstate", sync);
		root.addEventListener("hashchange", sync);
		["pushState", "replaceState"].forEach(function (fn) {
			var orig = root.history[fn];
			root.history[fn] = function () {
				var out = orig.apply(this, arguments);
				setTimeout(sync, 0);
				return out;
			};
		});
	}

	root.huf_generatedWorkspace = { slug: slug, isGeneratedRoute: isGeneratedRoute, sentence: sentence, plural: plural };
	if (root.document) {
		if (root.document.readyState === "loading") root.document.addEventListener("DOMContentLoaded", install);
		else install();
	}
})(typeof window !== "undefined" ? window : globalThis);
