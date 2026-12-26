/**
 * The Huf tab of the Frappe Builder editor: checks the open page. Read only, and no model call.
 *
 * Builder loads this file as it is (see builder/plugins/app_plugins.py), so it is a plain ES module
 * with no build step. Keep it one file: only the entry URL carries a checksum, so a second file
 * could be served from an old cache. Vue here is the runtime-only build: h(), no templates.
 */
import { lucideIcon, leftPanelTabs, useBuilderStore, useCanvasStore, usePageStore } from "builder";
import { Badge, Button, frappeRequest, LoadingIndicator, toast } from "frappe-ui";
import { computed, h, onMounted, ref, shallowRef, watch } from "vue";

const TAB = "huf-page-check";
// The editor keeps the browser's own list indent.
const LIST = "list-style:none;margin:0;padding:0";
const REPORT_METHOD = "huf.ai.deskai.builder_authoring.editor_api.page_report";

/** Huf drops empty microseconds from a revision, so drop them here too before comparing. */
const toRevision = (modified) => String(modified).replace(/\.000000$/, "");

const errorText = (error) => error?.messages?.[0] || error?.message || "The check did not run.";

/** The report of the open page. A late answer for a page the user has left is dropped. */
const useReport = (pageStore, builderStore) => {
	const report = shallowRef(null);
	const error = ref("");
	const loading = ref(false);
	let latest = 0;

	const pageId = computed(() => pageStore.activePage?.name ?? null);
	const isOpen = computed(() => builderStore.leftPanelActiveTab === TAB);

	const run = async () => {
		const page = pageId.value;
		if (!page) return;
		const request = ++latest;
		loading.value = true;
		error.value = "";
		try {
			// the check reads the saved page, so let a running save end first
			await pageStore.waitTillPageIsSaved?.();
			const result = await frappeRequest({ url: REPORT_METHOD, method: "GET", params: { page } });
			if (request === latest) report.value = result;
		} catch (failure) {
			if (request === latest) error.value = errorText(failure);
		} finally {
			if (request === latest) loading.value = false;
		}
	};

	const runWhenOpen = () => {
		if (isOpen.value && pageId.value && report.value?.page !== pageId.value) void run();
	};

	watch(pageId, () => {
		latest++;
		loading.value = false;
		report.value = null;
		error.value = "";
		runWhenOpen();
	});
	watch(isOpen, runWhenOpen);
	onMounted(runWhenOpen);

	const isStale = computed(() => {
		const modified = pageStore.activePage?.modified;
		return Boolean(report.value?.revision && modified && toRevision(modified) !== report.value.revision);
	});

	return { report, error, loading, run, pageId, isStale };
};

const heading = (text, count) =>
	h("div", { class: "flex items-center justify-between text-sm font-medium text-ink-gray-7" }, [
		h("span", text),
		count ? h(Badge, { label: String(count), theme: "gray" }) : null,
	]);

const hint = (text) => h("p", { class: "text-p-sm text-ink-gray-5" }, text);

const SEVERITY = {
	error: { label: "Fix", theme: "red" },
	warn: { label: "Review", theme: "amber" },
	info: { label: "Note", theme: "gray" },
};

const findingRow = (finding, index, findBlock, onSelect) => {
	const severity = SEVERITY[finding.severity] ?? SEVERITY.warn;
	const block = findBlock(finding.block);
	const select = block ? () => onSelect(block) : null;
	const action = select && {
		role: "button",
		tabindex: 0,
		title: "Select this block",
		onClick: select,
		onKeydown: (event) => {
			if (event.key !== "Enter" && event.key !== " ") return;
			event.preventDefault();
			event.stopPropagation();
			select();
		},
	};
	return h(
		"li",
		{
			key: index,
			...action,
			class: [
				"flex flex-col gap-1 rounded-4 border border-outline-gray-2 p-2",
				select ? "cursor-pointer hover:bg-surface-gray-2" : "",
			],
		},
		[
			h("div", { class: "flex items-center justify-between gap-2" }, [
				h(Badge, { label: severity.label, theme: severity.theme }),
				finding.where ? h("span", { class: "truncate text-xs text-ink-gray-5" }, finding.where) : null,
			]),
			h("p", { class: "text-p-sm text-ink-gray-7" }, finding.message),
			finding.fix ? h("p", { class: "text-p-sm text-ink-gray-5" }, finding.fix) : null,
		],
	);
};

const findingsSection = (report, findBlock, onSelect) => {
	const findings = report.findings;
	return h("section", { class: "flex flex-col gap-2" }, [
		heading("To fix", findings.length),
		findings.length
			? h(
					"ul",
					{ class: "flex flex-col gap-2", style: LIST },
					findings.map((finding, index) => findingRow(finding, index, findBlock, onSelect)),
			  )
			: hint("The check found nothing to fix."),
	]);
};

const exposureItem = (item, index) =>
	h("li", { key: index, class: "flex flex-col gap-1 rounded-4 bg-surface-gray-1 p-2" }, [
		h("div", { class: "flex items-center justify-between gap-2" }, [
			h("span", { class: "truncate text-sm text-ink-gray-9" }, item.doctype),
			item.all_records ? h(Badge, { label: "All records", theme: "amber" }) : null,
		]),
		item.fields.length ? h("p", { class: "text-p-sm text-ink-gray-7" }, item.fields.join(", ")) : null,
		item.filter ? h("p", { class: "text-p-sm text-ink-gray-5" }, `Only where ${item.filter}`) : null,
		item.matching ? h("p", { class: "text-p-sm text-ink-gray-5" }, `Matching records now: ${item.matching}`) : null,
		item.personal_fields.length
			? h("p", { class: "text-p-sm text-ink-amber-7" }, `May be personal data: ${item.personal_fields.join(", ")}`)
			: null,
	]);

const exposureSection = (report) => {
	const { known, items, reason } = report.exposure;
	const list = items.length ? h("ul", { class: "flex flex-col gap-2", style: LIST }, items.map(exposureItem)) : null;
	let note = null;
	if (!known) note = hint(reason || "Huf cannot tell which records this page shows.");
	else if (!list) note = hint("This page has no data script, so it shows no site records.");
	const reader = report.guest_visible ? "Visitors" : "Signed-in users";
	const title = report.published ? `${reader} can read` : `${reader} can read once published`;
	return h("section", { class: "flex flex-col gap-2" }, [heading(title), note, list]);
};

const statusSection = (report) =>
	h("div", { class: "flex flex-wrap items-center gap-1" }, [
		h(Badge, { label: report.origin.label, theme: report.origin.built_by_huf ? "green" : "gray" }),
		h(Badge, { label: report.published ? "Live" : "Draft", theme: report.published ? "blue" : "gray" }),
		report.published && report.has_draft ? h(Badge, { label: "Unpublished changes", theme: "amber" }) : null,
	]);

const Panel = {
	name: "HufPageCheck",
	setup() {
		const pageStore = usePageStore();
		const canvasStore = useCanvasStore();
		const { report, error, loading, run, pageId, isStale } = useReport(pageStore, useBuilderStore());

		// read while drawing, so a finding stops being clickable when its block is gone
		const findBlock = (blockId) => (blockId && canvasStore.activeCanvas?.findBlock?.(blockId)) || null;
		const selectBlock = (block) => canvasStore.selectBlock(block, null, false, true);

		const copyBrief = async () => {
			try {
				await navigator.clipboard.writeText(report.value.brief);
				toast.success("Brief copied");
			} catch {
				toast.error("The browser did not allow the copy.");
			}
		};

		const results = () => {
			if (!report.value) return loading.value ? [h(LoadingIndicator, { class: "size-4 text-ink-gray-5" })] : [];
			if (!report.value.available) return [hint(report.value.reason)];
			return [
				statusSection(report.value),
				isStale.value ? hint("The page changed after this check. Check again.") : null,
				findingsSection(report.value, findBlock, selectBlock),
				exposureSection(report.value),
				h(Button, {
					label: "Copy brief for a coding agent",
					iconLeft: "lucide-copy",
					class: "w-full",
					disabled: isStale.value || loading.value,
					onClick: copyBrief,
				}),
			];
		};

		return () =>
			h("div", { class: "flex flex-col gap-4 p-3" }, [
				h("div", { class: "flex items-center justify-between" }, [
					h("span", { class: "text-sm font-medium text-ink-gray-7" }, "Huf page check"),
					pageId.value
						? h(Button, { label: "Check again", variant: "ghost", loading: loading.value, onClick: run })
						: null,
				]),
				pageId.value ? null : hint("Open a page to check it."),
				error.value ? h("p", { class: "text-p-sm text-ink-red-7", role: "alert" }, error.value) : null,
				...results(),
			]);
	},
};

export default {
	install(_app, context) {
		leftPanelTabs.register({
			name: TAB,
			label: "Huf page check",
			icon: lucideIcon("lucide-list-checks"),
			keepOpenOnSelection: true,
			component: Panel,
		});
		context.setOpenHandler(() => (useBuilderStore().leftPanelActiveTab = TAB));
	},
};
