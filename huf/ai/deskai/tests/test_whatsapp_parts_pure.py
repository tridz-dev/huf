"""Pure tests for whatsapp_parts send_errors, message_status_order, bridge_utils."""

from unittest.mock import patch

import pytest
import requests
from urllib3.exceptions import NewConnectionError

from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.gateway_adapters.whatsapp_parts import bridge_utils as bu
from huf.ai.gateway_adapters.whatsapp_parts import send_errors as se
from huf.ai.gateway_adapters.whatsapp_parts.message_status_order import message_status_regresses as regresses


@pytest.mark.parametrize(
	"cur,new,expected",
	[
		("", "sent", False), (None, "read", False), ("weird", "sent", False),
		("sent", "sent", True), ("read", "read", True),
		("sent", "delivered", False), ("delivered", "sent", True), ("read", "delivered", True),
		("delivered", "read", False), ("read", "played", False), ("played", "read", True),
		("delivered", "failed", True), ("read", "failed", True), ("sent", "failed", False),
		("failed", "sent", True), ("failed", "delivered", False), ("failed", "read", False),
		("READ", "Delivered", True),
	],
)
def test_message_status_order(cur, new, expected):
	assert regresses(cur, new) is expected


def test_clean_reason_and_parse_ts():
	assert bu._clean_reason("NONE") == "" and bu._clean_reason(" none ") == "" and bu._clean_reason(None) == ""
	assert bu._clean_reason("  INVALID  ") == "INVALID"
	assert bu._parse_ts("2026-01-02T03:04:05").tzinfo is not None
	assert bu._parse_ts("2026-01-02T03:04:05+05:30").utcoffset().total_seconds() == 19800
	assert bu._parse_ts("garbage") is None and bu._parse_ts(None) is None


def test_button_sig_defaults_blank():
	rows = [{"button_type": "Quick Reply", "button_label": "Hi"}, {"website_url": "u", "phone_number": "1"}]
	assert bu._button_sig(rows) == [("Quick Reply", "Hi", "", ""), ("", "", "u", "1")]
	assert bu._button_sig([]) == []


def test_parts_error_copies_lists_and_str_is_cause():
	cause = ValueError("boom")
	sent, rest = ["w1"], ["p2"]
	err = se.WhatsAppPartsError(cause, sent, rest)
	sent.append("zz")
	assert err.sent_ids == ["w1"] and err.remaining == ["p2"] and err.cause is cause and str(err) == "boom"


def test_fallback_unavailable_is_window_closed_with_code():
	err = se.WhatsAppFallbackUnavailable("no tpl", "no_fallback")
	assert isinstance(err, se.WhatsAppWindowClosed) and err.code == "no_fallback"


def test_send_error_uses_given_classification_or_classifies_message():
	given = {"code": 5}
	assert se.WhatsAppSendError("m", given).classification is given
	with patch.object(se.we, "classify", return_value={"kind": "k"}) as c:
		assert se.WhatsAppSendError("m").classification == {"kind": "k"}
	c.assert_called_once_with("m")


def test_provably_unsent_window_closed_and_refusals():
	assert se.is_provably_unsent(se.WhatsAppWindowClosed("x")) is True
	assert se.is_provably_unsent(bridge.BridgeError({"error": "opted_out"})) is True
	assert se.is_provably_unsent(RuntimeError("?")) is False
	assert se.is_provably_unsent(requests.ReadTimeout()) is False


def test_provably_unsent_connect_failures():
	assert se.is_provably_unsent(requests.ConnectTimeout()) is True
	reason = NewConnectionError(None, "refused")
	assert se.is_provably_unsent(requests.ConnectionError(type("A", (), {"reason": reason})())) is True
	wrapped = ValueError("x")
	wrapped.__cause__ = requests.ConnectTimeout()
	assert se.is_provably_unsent(wrapped) is True


def test_provably_unsent_by_graph_code():
	def err(code):
		return se.WhatsAppSendError("m", {"code": code, "kind": "x"})
	assert se.is_provably_unsent(err(131047)) is True
	assert se.is_provably_unsent(err(1)) is False and se.is_provably_unsent(err(2)) is False
	assert se.is_provably_unsent(se.WhatsAppSendError("m", {"code": None, "kind": "rate_limited"})) is True
	assert se.is_provably_unsent(se.WhatsAppSendError("m", {"code": None, "kind": "other"})) is False


def test_provably_unsent_parts_error_only_when_nothing_sent():
	cause = se.WhatsAppWindowClosed("x")
	assert se.is_provably_unsent(se.WhatsAppPartsError(cause, [], ["p"])) is True
	assert se.is_provably_unsent(se.WhatsAppPartsError(cause, ["w1"], ["p"])) is False


def test_classify_send_exception_unwraps_parts_and_returns_stored_classification():
	c = {"code": 9}
	assert se.classify_send_exception(se.WhatsAppPartsError(se.WhatsAppSendError("m", c), [], [])) is c


def test_classify_bridge_error_payload_fields():
	exc = bridge.BridgeError({"graph_code": None, "kind": "policy", "retryable": 1, "message": "m", "user_msg": "u", "operator_text": "op"})
	out = se.classify_send_exception(exc)
	assert out["kind"] == "policy" and out["retryable"] is True and out["message"] == "m"
	assert out["user_msg"] == "u" and out["operator_text"] == "op" and out["code"] is None


def test_classify_other_exception_delegates_to_classifier():
	with patch.object(se.we, "classify", return_value={"kind": "k"}) as c:
		boom = RuntimeError("x")
		assert se.classify_send_exception(boom) == {"kind": "k"}
	c.assert_called_once_with(boom)
