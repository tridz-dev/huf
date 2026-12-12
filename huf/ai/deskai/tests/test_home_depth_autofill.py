"""Deterministic home depth autofill."""

# ruff: noqa: S101

import copy

from huf.ai.deskai.app_builder import apply


def bp(doctypes, counts=(), lists=(), primary=None):
	home = {"counts": [{"label": c[0], "doctype": c[1]} for c in counts], "lists": [{"label": l[0], "doctype": l[1]} for l in lists]}
	if primary:
		home["primary"] = primary
	return {"title": "T", "role": "R", "doctypes": [{"name": n, "fields": []} for n in doctypes], "home": home}


def test_two_counts_become_three_and_one_list_becomes_two():
	b = bp(["Book", "Loan Request", "Member"], [("Books", "Book"), ("Members", "Member")], [("Books", "Book")])
	h = apply._fill_home_depth(b)
	assert [c["doctype"] for c in h["counts"]] == ["Book", "Member", "Loan Request"]
	assert h["counts"][2]["label"] == "Loan requests"
	assert len(h["lists"]) == 2 and h["lists"][1]["label"].startswith("Recently updated")


def test_full_stays_and_no_mutation():
	counts = [(f"C{i}", f"D{i}") for i in range(4)]
	b = bp([f"D{i}" for i in range(5)], counts, [("A", "D0"), ("B", "D1")])
	before = copy.deepcopy(b)
	h = apply._fill_home_depth(b)
	assert len(h["counts"]) == 4 and len(h["lists"]) == 2
	assert b == before


def test_input_not_mutated_when_filling():
	b = bp(["A", "B", "C"], [("As", "A")])
	before = copy.deepcopy(b)
	apply._fill_home_depth(b)
	assert b == before


def test_no_duplicates_and_single_doctype():
	b = bp(["Book"], [("Books", "Book")], [("Recently updated books", "Book")])
	h = apply._fill_home_depth(b)
	assert len(h["counts"]) == 1 and len(h["lists"]) == 1
	h = apply._fill_home_depth(bp(["Book"]))
	assert [c["label"] for c in h["counts"]] == ["Books"]
	assert [l["label"] for l in h["lists"]] == ["Recently updated books"]


def test_list_prefers_primary_doctype():
	b = bp(["A", "B"], lists=[("x", "A")], primary={"doctype": "B", "label": "New B", "open": "new"})
	assert apply._fill_home_depth(b)["lists"][1]["doctype"] == "B"


def test_colliding_names_get_unique_series_prefixes_instead_of_a_rejection():
	from huf.ai.deskai.app_builder.apply import _prefixes
	from huf.ai.deskai.app_builder.validation import series_prefix
	bp = {"doctypes": [{"name": "Library Book"}, {"name": "Library Borrower"}, {"name": "Library Branch"}]}
	assert _prefixes(bp) == {"Library Book": "LIBRARYB", "Library Borrower": "LIBRARY2", "Library Branch": "LIBRARY3"}
	assert series_prefix("Loan") == "LOAN"
