# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""The tabSeries / cleanup 1020 retry helpers (hermetic: no database access)."""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.testing import series_retry


def _deadlock(code):
	err = frappe.QueryDeadlockError(code)
	err.__cause__ = Exception(code, "Record has changed since last read")
	return err


class TestInsertRetrying(unittest.TestCase):
	def test_retries_once_after_1020(self):
		doc = MagicMock()
		doc.insert.side_effect = [_deadlock(1020), "inserted"]
		db = MagicMock()
		with patch.object(series_retry.frappe, "db", new=db):
			self.assertEqual(series_retry.insert_retrying_series_1020(doc), "inserted")
		self.assertEqual(doc.insert.call_count, 2)
		self.assertEqual(db.commit.call_count, 2)  # once before the insert, once to take a fresh snapshot for the retry

	def test_other_errors_propagate(self):
		doc = MagicMock()
		doc.insert.side_effect = _deadlock(1213)
		with patch.object(series_retry.frappe, "db", new=MagicMock()), self.assertRaises(frappe.QueryDeadlockError):
			series_retry.insert_retrying_series_1020(doc)
		self.assertEqual(doc.insert.call_count, 1)


class TestDeleteRetrying(unittest.TestCase):
	def test_plain_delete_needs_no_retry(self):
		with patch.object(series_retry.frappe, "delete_doc") as delete:
			series_retry.delete_doc_retrying_1020("Knowledge Source", "s1")
		delete.assert_called_once_with("Knowledge Source", "s1", force=True, ignore_permissions=True)

	def test_retries_once_on_1020_after_rollback(self):
		db = MagicMock()
		delete = MagicMock(side_effect=[_deadlock(1020), None])
		order = MagicMock()
		order.attach_mock(delete, "delete")
		order.attach_mock(db.rollback, "rollback")
		with patch.object(series_retry.frappe, "delete_doc", new=delete), patch.object(series_retry.frappe, "db", new=db):
			series_retry.delete_doc_retrying_1020("Knowledge Source", "s1")
		self.assertEqual([c[0] for c in order.mock_calls], ["delete", "rollback", "delete"])
		self.assertTrue(delete.call_args.kwargs["ignore_missing"])

	def test_second_1020_propagates(self):
		with patch.object(series_retry.frappe, "delete_doc", side_effect=[_deadlock(1020), _deadlock(1020)]), patch.object(
			series_retry.frappe, "db", new=MagicMock()
		):
			with self.assertRaises(frappe.QueryDeadlockError):
				series_retry.delete_doc_retrying_1020("Knowledge Source", "s1")

	def test_other_errors_propagate(self):
		with patch.object(series_retry.frappe, "delete_doc", side_effect=_deadlock(1213)) as delete:
			with self.assertRaises(frappe.QueryDeadlockError):
				series_retry.delete_doc_retrying_1020("Knowledge Source", "s1")
		self.assertEqual(delete.call_count, 1)
