# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""WP-2: broadcast recipient intake (normalize, prepare, parse_csv). Store and policy helpers are patched."""

import unittest
from unittest.mock import MagicMock, patch

from huf.ai.whatsapp.broadcast import recipients as br

BC = "BCAST-00001"
GW = "GW-BCAST"

# The site config may carry a WhatsApp outbound allow-list (benches inject one); these tests cover intake,
# not the allow-list, so treat it as absent for the whole module and restore it afterwards.
_allowlist_patch = patch("huf.ai.whatsapp.outbound_policy.allowlist_numbers", return_value=None)


def setUpModule():
	_allowlist_patch.start()


def tearDownModule():
	_allowlist_patch.stop()


def _broadcast(category="UTILITY", max_recipients=1000):
	doc = MagicMock(name="broadcast")
	doc.gateway = GW
	doc.category = category
	doc.max_recipients = max_recipients
	return doc


class TestNormalizeRecipient(unittest.TestCase):
	def test_plus_spaces_dashes_parens_become_digits(self):
		self.assertEqual(br.normalize_recipient("+1 (555) 000-1111"), "15550001111")

	def test_double_zero_prefix_is_stripped(self):
		self.assertEqual(br.normalize_recipient("0044 7700 900123"), "447700900123")

	def test_numeric_input_accepted(self):
		self.assertEqual(br.normalize_recipient(447700900123), "447700900123")

	def test_too_short_is_invalid(self):
		self.assertIsNone(br.normalize_recipient("1234567"))

	def test_too_long_is_invalid(self):
		self.assertIsNone(br.normalize_recipient("1" * 16))

	def test_letters_only_is_invalid(self):
		self.assertIsNone(br.normalize_recipient("call me"))

	def test_empty_and_none_are_invalid(self):
		self.assertIsNone(br.normalize_recipient(""))
		self.assertIsNone(br.normalize_recipient("   "))
		self.assertIsNone(br.normalize_recipient(None))

	def test_bsuid_passes_through(self):
		self.assertEqual(br.normalize_recipient("IN.4608123"), "IN.4608123")


class TestParseCsv(unittest.TestCase):
	def test_bom_and_phone_header(self):
		rows = br.parse_csv("﻿phone\n+15550001111\n15550002222\n")
		self.assertEqual([r["recipient"] for r in rows], ["+15550001111", "15550002222"])
		self.assertEqual(rows[0]["params"], {"body": []})

	def test_recipient_header_variant_and_case(self):
		rows = br.parse_csv(" Recipient \n15550001111\n")
		self.assertEqual(rows[0]["recipient"], "15550001111")

	def test_phone_number_and_dashed_header_variants(self):
		self.assertEqual(br.parse_csv("Phone_Number\n15550001111\n")[0]["recipient"], "15550001111")
		self.assertEqual(br.parse_csv("phone-number\n15550001111\n")[0]["recipient"], "15550001111")

	def test_quoted_fields_with_commas_and_newlines(self):
		text = 'name,phone,city\n"Doe, Jane",15550001111,"Austin, TX"\n'
		rows = br.parse_csv(text)
		self.assertEqual(rows[0]["recipient"], "15550001111")
		self.assertEqual(rows[0]["params"], {"body": ["Doe, Jane", "Austin, TX"]})

	def test_extra_columns_become_body_in_column_order(self):
		text = "first,phone,last\nAna,15550001111,Lee\n"
		rows = br.parse_csv(text)
		self.assertEqual(rows[0]["params"], {"body": ["Ana", "Lee"]})

	def test_blank_lines_skipped_and_short_rows_padded(self):
		text = "phone,a,b\n\n15550001111,x\n   \n15550002222,y,z\n"
		rows = br.parse_csv(text)
		self.assertEqual(len(rows), 2)
		self.assertEqual(rows[0]["params"], {"body": ["x", ""]})
		self.assertEqual(rows[1]["params"], {"body": ["y", "z"]})

	def test_missing_phone_column_raises(self):
		with self.assertRaises(ValueError):
			br.parse_csv("name,city\nAna,Austin\n")

	def test_empty_text_returns_no_rows(self):
		self.assertEqual(br.parse_csv(""), [])


class TestPrepare(unittest.TestCase):
	def setUp(self):
		self.inserted = []
		self.existing = set()
		self.active = 0
		self.opted_out = set()
		self.marketing_stopped = set()
		self.broadcast = _broadcast()

		patches = [
			patch.object(br, "_load_broadcast", side_effect=lambda name: self.broadcast),
			patch.object(br, "_existing_names", side_effect=lambda name: set(self.existing)),
			patch.object(br, "_active_count", side_effect=lambda name: self.active),
			patch.object(br, "_row_values", side_effect=self._insert),
			patch("huf.ai.gateway_service.is_opted_out", side_effect=lambda gw, s: s in self.opted_out),
			patch(
				"huf.ai.whatsapp.account_events.is_marketing_allowed",
				side_effect=lambda gw, s: s not in self.marketing_stopped,
			),
		]
		for p in patches:
			p.start()
			self.addCleanup(p.stop)

	def _insert(self, broadcast, recipient, status, skip_reason, params, consent_source, consent_at, **_kw):
		self.inserted.append(
			{
				"recipient": recipient,
				"status": status,
				"skip_reason": skip_reason,
				"params": params,
				"consent_source": consent_source,
				"consent_at": consent_at,
			}
		)

	def _prepare(self, rows):
		return br.prepare(BC, rows)

	def test_queues_valid_recipients_and_recounts(self):
		result = self._prepare([{"recipient": "+15550001111"}, {"recipient": "447700900123"}])
		self.assertEqual(result["added"], 2)
		self.assertEqual(result["skipped"], [])
		self.assertEqual(result["invalid"], [])
		self.assertEqual([r["status"] for r in self.inserted], ["queued", "queued"])
		self.broadcast.recount.assert_called_once()

	def test_dedupes_within_input(self):
		result = self._prepare([{"recipient": "+15550001111"}, {"recipient": "1-555-000-1111"}])
		self.assertEqual(result["added"], 1)
		self.assertEqual(result["skipped"], [{"recipient": "15550001111", "reason": "duplicate"}])

	def test_dedupes_against_existing_rows(self):
		self.existing = {f"{BC}-15550001111"}
		result = self._prepare([{"recipient": "15550001111"}])
		self.assertEqual(result["added"], 0)
		self.assertEqual(result["skipped"], [{"recipient": "15550001111", "reason": "duplicate"}])
		self.assertEqual(self.inserted, [])

	def test_invalid_numbers_reported_and_not_stored(self):
		result = self._prepare([{"recipient": "abc"}, {"recipient": "123"}, {"recipient": "15550001111"}])
		self.assertEqual(result["added"], 1)
		self.assertEqual(len(result["invalid"]), 2)
		self.assertEqual(result["invalid"][0]["reason"], "invalid_number")
		self.assertEqual(len(self.inserted), 1)

	def test_stop_contact_stored_as_skipped_with_reason(self):
		self.opted_out.add("15550001111")
		result = self._prepare([{"recipient": "15550001111"}])
		self.assertEqual(result["added"], 0)
		self.assertEqual(result["skipped"], [{"recipient": "15550001111", "reason": "opted_out"}])
		self.assertEqual(self.inserted[0]["status"], "skipped")
		self.assertEqual(self.inserted[0]["skip_reason"], "opted_out")

	def test_marketing_stopped_contact_skipped_for_marketing_only(self):
		self.marketing_stopped.add("447700900123")
		self.broadcast.category = "MARKETING"
		result = self._prepare([{"recipient": "447700900123"}])
		self.assertEqual(result["skipped"], [{"recipient": "447700900123", "reason": "marketing_opted_out"}])

		self.inserted.clear()
		self.broadcast.category = "UTILITY"
		result = self._prepare([{"recipient": "447700900123"}])
		self.assertEqual(result["added"], 1)
		self.assertEqual(result["skipped"], [])

	def test_us_plus_one_skipped_for_marketing_only(self):
		self.broadcast.category = "MARKETING"
		result = self._prepare([{"recipient": "+1 555 000 1111"}, {"recipient": "447700900123"}])
		self.assertEqual(result["added"], 1)
		self.assertEqual(result["skipped"], [{"recipient": "15550001111", "reason": "us_plus_one_marketing"}])

		self.inserted.clear()
		self.broadcast.category = "UTILITY"
		result = self._prepare([{"recipient": "+1 555 000 1111"}])
		self.assertEqual(result["added"], 1)
		self.assertEqual(result["skipped"], [])

	def test_bsuid_recipient_skipped_by_outbound_policy(self):
		result = self._prepare([{"recipient": "IN.4608123"}])
		self.assertEqual(result["added"], 0)
		self.assertEqual(result["skipped"], [{"recipient": "IN.4608123", "reason": "bsuid_recipient"}])

	def test_max_recipients_enforced_against_active_rows(self):
		self.broadcast.max_recipients = 2
		self.active = 1  # one queued row already exists
		result = self._prepare([{"recipient": "15550001111"}, {"recipient": "15550002222"}])
		self.assertEqual(result["added"], 1)
		self.assertEqual(result["skipped"], [{"recipient": "15550002222", "reason": "max_recipients"}])
		self.assertEqual([r["recipient"] for r in self.inserted], ["15550001111"])
		self.assertTrue(result["capped"])
		self.assertEqual(result["capped_count"], 1)
		self.assertEqual(result["cap"], 2)

	def test_under_cap_is_not_capped(self):
		self.broadcast.max_recipients = 5
		result = self._prepare([{"recipient": "15550001111"}])
		self.assertFalse(result["capped"])
		self.assertEqual(result["capped_count"], 0)

	def test_max_recipients_does_not_count_skipped_policy_rows(self):
		self.broadcast.max_recipients = 1
		self.opted_out.add("15550001111")
		result = self._prepare([{"recipient": "15550001111"}, {"recipient": "15550002222"}])
		self.assertEqual(result["added"], 1)
		self.assertEqual(result["skipped"], [{"recipient": "15550001111", "reason": "opted_out"}])

	def test_max_skipped_contact_is_not_stored_so_a_later_run_can_add_it(self):
		self.broadcast.max_recipients = 1
		result = self._prepare([{"recipient": "15550001111"}, {"recipient": "15550002222"}])
		self.assertEqual(result["skipped"], [{"recipient": "15550002222", "reason": "max_recipients"}])
		self.assertEqual([r["recipient"] for r in self.inserted], ["15550001111"])

	def test_params_and_consent_are_stored(self):
		self._prepare(
			[
				{
					"recipient": "15550001111",
					"params": {"body": ["Ana"]},
					"consent_source": "CSV import",
					"consent_at": "2026-10-27 09:00:00",
				}
			]
		)
		row = self.inserted[0]
		self.assertEqual(row["params"], {"body": ["Ana"]})
		self.assertEqual(row["consent_source"], "CSV import")
		self.assertEqual(row["consent_at"], "2026-10-27 09:00:00")

	def test_non_dict_params_are_dropped(self):
		self._prepare([{"recipient": "15550001111", "params": "oops"}])
		self.assertIsNone(self.inserted[0]["params"])


class TestPrepareBulkWrite(unittest.TestCase):
	"""ST-3: rows are written in one bulk INSERT IGNORE after validation; rows a concurrent call wrote first are reported
	as duplicates instead of raising DuplicateEntryError."""

	def setUp(self):
		self.writes = []
		self.lost = set()
		patches = [
			patch.object(br, "_load_broadcast", return_value=_broadcast()),
			patch.object(br, "_existing_names", return_value=set()),
			patch.object(br, "_active_count", return_value=0),
			patch.object(br, "_total_count", return_value=0),
			patch.object(br, "_policy_reason", side_effect=lambda gw, r, m: "opted_out" if r.endswith("9") else None),
			patch.object(br, "_row_values", side_effect=lambda b, r, status, *a, **k: {"name": f"{b}-{r}", "recipient": r, "status": status}),
			patch.object(br, "_bulk_insert", side_effect=self._bulk),
			patch.object(br, "_field_rules", return_value=[]),
		]
		for p in patches:
			p.start()
			self.addCleanup(p.stop)

	def _bulk(self, broadcast, rows):
		self.writes.append([r["recipient"] for r in rows])
		return {f"{broadcast}-{r}" for r in self.lost}

	def test_one_bulk_write_per_call_in_input_order(self):
		res = br.prepare(BC, [{"recipient": "1555000000%d" % i} for i in range(5)])
		self.assertEqual(len(self.writes), 1)
		self.assertEqual(self.writes[0], ["1555000000%d" % i for i in range(5)])
		self.assertEqual(res["added"], 5)

	def test_rows_written_concurrently_are_duplicates_not_errors(self):
		self.lost = {"15550000001", "15550000009"}  # a queued row and a policy-skipped row, both already written
		res = br.prepare(BC, [{"recipient": r} for r in ("15550000001", "15550000002", "15550000009")])
		self.assertEqual(res["added"], 1)
		self.assertEqual(sorted((s["recipient"], s["reason"]) for s in res["skipped"]),
			[("15550000001", "duplicate"), ("15550000009", "duplicate")])
		self.assertEqual(res["skipped_total"], 2)


class TestBulkInsert(unittest.TestCase):
	"""R7 U1: a plain multi-row INSERT that tolerates only duplicate keys (no INSERT IGNORE)."""

	def _run(self, rows, db_type="mariadb"):
		with patch.object(br.frappe, "db") as db, patch.object(br.frappe, "get_all", return_value=[rows[0]["name"], rows[2]["name"]]) as ga, \
				patch.object(br.frappe, "session", MagicMock(user="u@x")), patch.object(br.frappe, "conf", MagicMock(db_type=db_type)), \
				patch.object(br, "_now", return_value="2026-12-22 10:00:00.000001"), patch.object(br.policy, "get", return_value=1000):
			lost = br._bulk_insert(BC, [None, *rows])
		return lost, db, ga

	def test_duplicate_key_update_not_insert_ignore(self):
		rows = [{"name": f"{BC}-1555000000{i}", "recipient": f"1555000000{i}"} for i in range(3)]
		lost, db, ga = self._run(rows)
		self.assertEqual(lost, {rows[1]["name"]})
		db.bulk_insert.assert_not_called()
		sql, values = db.sql.call_args.args
		self.assertNotIn("IGNORE", sql.upper())
		self.assertTrue(sql.endswith("ON DUPLICATE KEY UPDATE `name` = `name`"))
		self.assertEqual(sql.count("(%s, %s, %s, %s, %s, %s)"), 3)  # name, recipient + 4 stamp columns
		self.assertEqual(len(values), 3 * 6)
		self.assertEqual(ga.call_args.kwargs["filters"]["creation"], "2026-12-22 10:00:00.000001")

	def test_postgres_conflict_on_name_only(self):
		with patch.object(br.frappe, "conf", MagicMock(db_type="postgres")):
			sql = br._insert_sql(["name", "recipient"], 2)
		self.assertTrue(sql.endswith('ON CONFLICT ("name") DO NOTHING'))
		self.assertIn('"tabWhatsApp Broadcast Recipient"', sql)

	def test_nothing_to_write_touches_no_db(self):
		with patch.object(br.frappe, "db") as db:
			self.assertEqual(br._bulk_insert(BC, [None, None]), set())
		db.sql.assert_not_called()


RULES = [
	("broadcast", "Link", None, True, "WhatsApp Broadcast"),
	("recipient", "Data", 40, True, None),
	("status", "Select", None, False, "queued\nskipped"),
	("consent_source", "Data", 200, False, None),
	("consent_at", "Datetime", None, False, None),
	("fallback_sms_gateway", "Link", None, False, "Gateway"),
	("fallback_email", "Data", None, False, "Email"),
]


class TestRowProblem(unittest.TestCase):
	"""R7 U1: per-row validation that Document.insert used to run, before the bulk write."""

	def _row(self, **kw):
		return {"broadcast": BC, "recipient": "15550000001", "status": "queued", **kw}

	def _check(self, row, gateways=("GW-SMS",)):
		return br._row_problem(row, RULES, lambda name: name in gateways)

	def test_valid_row_passes_and_date_is_normalised(self):
		row = self._row(consent_at="2026-12-01 10:00:00", fallback_sms_gateway="GW-SMS", fallback_email="a@b.co")
		self.assertIsNone(self._check(row))
		self.assertEqual(row["consent_at"], "2026-12-01 10:00:00.000000")

	def test_overlong_consent_source_rejected_not_truncated(self):
		row = self._row(consent_source="x" * 201)
		self.assertIn("consent_source is longer than 200", self._check(row))
		self.assertEqual(len(row["consent_source"]), 201)

	def test_default_varchar_length_applies(self):
		self.assertIn("fallback_email is longer than 140", self._check(self._row(fallback_email="a" * 140 + "@b.co")))

	def test_required(self):
		self.assertEqual(self._check(self._row(recipient="")), "recipient is required")

	def test_select_option(self):
		self.assertEqual(self._check(self._row(status="bogus")), "status has an invalid value")

	def test_bad_datetime(self):
		self.assertEqual(self._check(self._row(consent_at="not a date")), "consent_at is not a valid date and time")

	def test_bad_email(self):
		self.assertEqual(self._check(self._row(fallback_email="nope")), "fallback_email is not a valid email address")

	def test_missing_gateway_link(self):
		self.assertEqual(self._check(self._row(fallback_sms_gateway="GW-GONE")), "fallback_sms_gateway does not exist")

	def test_gateway_lookup_cached_per_call(self):
		with patch.object(br.frappe, "db") as db:
			db.exists.return_value = True
			ok = br._gateway_checker()
			self.assertTrue(ok("GW") and ok("GW") and ok("GW"))
		self.assertEqual(db.exists.call_count, 1)


class TestPrepareRejectsInvalidRow(unittest.TestCase):
	def test_invalid_row_reported_and_not_written_or_counted(self):
		writes = []
		with patch.object(br, "_load_broadcast", return_value=_broadcast()), patch.object(br, "_existing_names", return_value=set()), \
				patch.object(br, "_active_count", return_value=0), patch.object(br, "_total_count", return_value=0), \
				patch.object(br, "_policy_reason", return_value=None), patch.object(br, "_field_rules", return_value=RULES), \
				patch.object(br, "_row_values", side_effect=lambda b, r, status, s, p, cs, ca, **k: {"broadcast": b, "name": f"{b}-{r}", "recipient": r, "status": status, "consent_source": cs}), \
				patch.object(br, "_bulk_insert", side_effect=lambda b, rows: writes.append(rows) or set()):
			res = br.prepare(BC, [{"recipient": "15550000001", "consent_source": "y" * 300}, {"recipient": "15550000002"}])
		self.assertEqual(res["added"], 1)
		self.assertEqual(res["invalid"][0]["reason"], "invalid_field: consent_source is longer than 200 characters")
		self.assertEqual([r["recipient"] for r in writes[0]], ["15550000002"])


if __name__ == "__main__":
	unittest.main()
