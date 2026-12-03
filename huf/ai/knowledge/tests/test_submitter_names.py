"""Bench-less test: ingestion history rows carry the submitter's full name."""

from unittest.mock import patch

from huf.ai.knowledge import bulk_api


def test_submitter_name_prefers_full_name_and_falls_back_to_id():
	rows = [{"submitted_by": "admin@x.com"}, {"submitted_by": "bob@x.com"}, {"submitted_by": None}]
	with patch.object(bulk_api.frappe, "get_all", return_value=[("admin@x.com", "Asha Nair"), ("bob@x.com", None)]):
		out = bulk_api._with_submitter_names(rows)
	assert [r["submitted_by_name"] for r in out] == ["Asha Nair", "bob@x.com", None]
