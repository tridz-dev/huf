"""Ranking used by search_tools. Pure functions, no site needed."""

import unittest

from huf.ai.tools.lazy.search import rank_tools


def _entry(name, description="", service="General"):
	return {"tool_name": name, "service": service, "description": description}


CATALOG = [
	_entry("create_sales_invoice", "Create a Sales Invoice for a customer.", "Accounts"),
	_entry("create_lead", "Create a CRM lead.", "CRM"),
	_entry("list_invoices", "List invoices with filters.", "Accounts"),
	_entry("send_email", "Send an email to a recipient.", "Gmail"),
	_entry("github_list_issues", "List issues in a repository.", "MCP: GitHub"),
]


def _names(query, limit=10, catalog=CATALOG):
	return [entry["tool_name"] for entry in rank_tools(catalog, query, limit)]


class TestRankTools(unittest.TestCase):
	def test_words_need_not_be_adjacent(self):
		self.assertEqual(_names("create an invoice")[0], "create_sales_invoice")

	def test_common_verb_does_not_hide_the_specific_word(self):
		self.assertEqual(_names("list issues")[0], "github_list_issues")

	def test_plural_and_singular_match(self):
		self.assertIn("list_invoices", _names("invoice"))
		self.assertIn("create_sales_invoice", _names("invoices"))

	def test_partial_word_matches(self):
		self.assertEqual(_names("mail"), ["send_email"])

	def test_service_name_is_searchable(self):
		self.assertEqual(_names("github"), ["github_list_issues"])

	def test_camel_case_and_non_latin_text(self):
		catalog = [_entry("getStockBalance"), _entry("invoice_ar", "إنشاء فاتورة")]
		self.assertEqual(_names("stock", catalog=catalog), ["getStockBalance"])
		self.assertEqual(_names("فاتورة", catalog=catalog), ["invoice_ar"])

	def test_no_match_empty_query_and_limit(self):
		self.assertEqual(_names("weather"), [])
		self.assertEqual(len(_names("", limit=2)), 2)
		self.assertEqual(len(_names("list create", limit=2)), 2)
		self.assertEqual(_names("anything", catalog=[]), [])


if __name__ == "__main__":
	unittest.main()
