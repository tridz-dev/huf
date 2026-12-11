frappe.pages["huf_relative_report"].on_page_load = function (wrapper) {
	var page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Report"),
		single_column: true,
	});
	var pageLength = 50;
	var reportId = new URLSearchParams(window.location.search).get("report_id");
	var start = 0;

	page.main.html(
		'<section class="huf-relative-report" aria-labelledby="huf-relative-report-title">' +
			'<h2 id="huf-relative-report-title" class="huf-relative-report-title"></h2>' +
			'<div class="huf-relative-report-status text-muted" role="status" aria-live="polite"></div>' +
			'<div class="huf-relative-report-table-wrap" style="overflow-x:auto; display:none;">' +
			'<table class="table table-bordered huf-relative-report-table"><caption class="sr-only"></caption>' +
			"<thead></thead><tbody></tbody></table></div>" +
			'<nav class="huf-relative-report-pagination" aria-label="' +
				__("Report pages") +
			'" style="display:none; margin-top: 12px;">' +
			'<button type="button" class="btn btn-default huf-relative-report-prev">' +
				__("Previous") +
			'</button> <span class="huf-relative-report-page" aria-live="polite"></span> ' +
			'<button type="button" class="btn btn-default huf-relative-report-next">' +
				__("Next") +
			"</button></nav></section>"
	);

	var $status = page.main.find(".huf-relative-report-status");
	var $tableWrap = page.main.find(".huf-relative-report-table-wrap");
	var $table = page.main.find(".huf-relative-report-table");
	var $pagination = page.main.find(".huf-relative-report-pagination");
	var $prev = page.main.find(".huf-relative-report-prev");
	var $next = page.main.find(".huf-relative-report-next");

	function valueText(value) {
		if (value === null || value === undefined) return "";
		if (typeof value === "object") return JSON.stringify(value);
		return String(value);
	}

	function render(result) {
		var columns = Array.isArray(result.columns) ? result.columns : [];
		var rows = Array.isArray(result.rows) ? result.rows : [];
		var $head = $table.find("thead").empty();
		var $body = $table.find("tbody").empty();
		var $headerRow = $("<tr>");

		columns.forEach(function (column) {
			$("<th scope='col'>").text(frappe.model.unscrub(column)).appendTo($headerRow);
		});
		$head.append($headerRow);
		$table.find("caption").text(result.report_id || reportId);
		page.main.find(".huf-relative-report-title").text(result.report_id || reportId);
		$tableWrap.show();
		$status.text(rows.length ? "" : __("No records found."));

		rows.forEach(function (row) {
			var $row = $("<tr>");
			columns.forEach(function (column) {
				$("<td>").text(valueText(row && row[column])).appendTo($row);
			});
			$body.append($row);
		});

		$pagination.toggle(start > 0 || result.has_more);
		$prev.prop("disabled", start === 0);
		$next.prop("disabled", !result.has_more);
		page.main.find(".huf-relative-report-page").text(
			rows.length ? __("Rows {0}–{1}", [start + 1, start + rows.length]) : ""
		);
	}

	function load() {
		if (!reportId) {
			$status.text(__("A report was not specified."));
			return;
		}
		$status.text(__("Loading report…"));
		$tableWrap.hide();
		$pagination.hide();
		frappe.call({
			method: "huf.ai.deskai.app_builder.relative_reports.get_relative_report",
			args: { report_id: reportId, start: start, page_length: pageLength },
			callback: function (response) {
				if (response.message) {
					render(response.message);
				} else {
					$status.text(__("This report is unavailable."));
				}
			},
			error: function () {
				$tableWrap.hide();
				$pagination.hide();
				$status.text(__("You do not have permission to view this report, or it is unavailable."));
			},
		});
	}

	$prev.on("click", function () {
		if (start >= pageLength) {
			start -= pageLength;
			load();
		}
	});
	$next.on("click", function () {
		start += pageLength;
		load();
	});
	load();
};
