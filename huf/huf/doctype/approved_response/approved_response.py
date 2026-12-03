# Copyright (c) 2026, HUF and contributors
# For license information, please see license.txt

import hashlib
import re

import frappe
from frappe.model.document import Document
from frappe.utils import add_days, now_datetime


def question_hash(question: str | None) -> str:
	"""Stable hash of a normalised question (case/whitespace-insensitive)."""
	norm = re.sub(r"\s+", " ", (question or "").strip().lower())
	return hashlib.sha256(norm.encode("utf-8")).hexdigest()


class ApprovedResponse(Document):
	"""Reviewed question/answer pair. Stored only; retrieval-first consumption is a later change."""

	def validate(self):
		self.question_hash = question_hash(self.question)
		if not self.approved_at:
			self.approved_at = now_datetime()
		if self.ttl_days and int(self.ttl_days) > 0:
			self.expires_on = add_days(self.approved_at, int(self.ttl_days))
		else:
			self.expires_on = None
