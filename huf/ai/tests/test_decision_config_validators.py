"""Gateway pre-filter and Knowledge Source ingestion decision config validators."""

import unittest
from types import SimpleNamespace

import frappe

from huf.huf.doctype.gateway.gateway import Gateway
from huf.huf.doctype.knowledge_source.knowledge_source import KnowledgeSource


def _cfg(**kw):
    return SimpleNamespace(get=lambda k, d=None, _kw=kw: _kw.get(k, d), **kw)


class TestDecisionConfigValidators(unittest.TestCase):
    def test_gateway_active_mode_needs_policy(self):
        for mode in ("Shadow", "Enforce"):
            with self.assertRaises(frappe.ValidationError):
                Gateway._validate_pre_filter(_cfg(pre_filter_mode=mode, pre_filter_policy=""))

    def test_gateway_off_or_with_policy_is_fine(self):
        Gateway._validate_pre_filter(_cfg(pre_filter_mode="Off", pre_filter_policy=""))
        Gateway._validate_pre_filter(_cfg(pre_filter_mode=None, pre_filter_policy=None))
        Gateway._validate_pre_filter(_cfg(pre_filter_mode="Enforce", pre_filter_policy="p1"))

    def test_ingestion_active_mode_needs_policy(self):
        with self.assertRaises(frappe.ValidationError):
            KnowledgeSource.validate_ingestion_decision(_cfg(ingestion_decision_mode="Enforce", ingestion_decision_policy=None))

    def test_ingestion_off_or_with_policy_is_fine(self):
        KnowledgeSource.validate_ingestion_decision(_cfg(ingestion_decision_mode="Off", ingestion_decision_policy=None))
        KnowledgeSource.validate_ingestion_decision(_cfg(ingestion_decision_mode="Shadow", ingestion_decision_policy="p1"))
