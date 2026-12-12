"""Why knowledge sources were skipped during a search."""

from typing import Any, Dict, List

import frappe
from frappe import _

from ..library.search_health import partial_sqlite_input_ids


def get_search_diagnostics(source_names: List[str], errored=None) -> List[Dict[str, Any]]:
	"""
	Return diagnostic info for why sources were skipped during search.
	Used when search returns empty to provide actionable feedback.
	`errored` maps sources whose backend search raised to the plain reason shown to the user.
	"""
	diagnostics = []
	for source_name in source_names:
		try:
			source = frappe.get_doc("Knowledge Source", source_name)
			reason = None
			if isinstance(errored, dict) and errored.get(source_name):
				# This search just failed (and may have flagged the source Error): show why.
				reason = errored[source_name]
			elif source.disabled:
				reason = _("knowledge source is disabled")
			elif not frappe.has_permission("Knowledge Source", "read", source_name):
				reason = _("permission denied (requires read access to Knowledge Source)")
			elif source.status != "Ready" and not partial_sqlite_input_ids(source):
				reason = _("status is {0} (index not ready). Run 'Rebuild Index' or ensure Knowledge Inputs are processed.").format(
					source.status
				)
			elif errored and source_name in errored:
				reason = _("search failed for this source (see Error Log)")
			elif (source.get("total_chunks") or 0) > 0:
				reason = _("no passage matched this query and its filters (the index has {0} chunks)").format(
					source.get("total_chunks")
				)
			else:
				reason = _("index may be empty (no chunks)")
			diagnostics.append({
				"source": source_name,
				"status": source.status,
				"reason": reason,
			})
		except (frappe.DoesNotExistError, frappe.ValidationError):
			diagnostics.append({"source": source_name, "status": None, "reason": _("source does not exist")})
		except Exception as e:
			diagnostics.append({"source": source_name, "status": None, "reason": str(e)})

	return diagnostics
