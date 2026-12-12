"""T0: the OCR endpoint path (Mistral/Azure) with a faked litellm.ocr returning recorded-shape responses.
No network, no key, no LLM."""

import asyncio
import os
import shutil
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from huf.ai import ocr_engine as oe


def _page(index, md, dims=None):
	return types.SimpleNamespace(index=index, markdown=md, dimensions=dims)


def _resp(*pages):
	return types.SimpleNamespace(pages=list(pages))


class TestOcrEndpoint(unittest.TestCase):
	def setUp(self):
		self.dir = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, self.dir, True)
		self.path = os.path.join(self.dir, "scan.pdf")
		with open(self.path, "wb") as f:
			f.write(b"%PDF-1.4 fake")
		sleep = patch.object(oe.asyncio, "sleep", AsyncMock())
		self.sleep = sleep.start()
		self.addCleanup(sleep.stop)
		lg = patch.object(oe, "_log_error")
		lg.start()
		self.addCleanup(lg.stop)

	def run_ep(self, ocr, **kw):
		import litellm

		with patch.object(litellm, "ocr", ocr, create=True):
			return asyncio.run(oe._process_with_ocr_endpoint(
				self.path, kw.pop("model", "mistral/mistral-ocr-latest"), "KEY", "application/pdf", **kw))

	def test_pages_to_markdown_and_offsets(self):
		ocr = MagicMock(return_value=_resp(_page(0, "# Invoice"), _page(1, "Total 5"), _page(2, "")))
		res = self.run_ep(ocr)
		self.assertTrue(res.success)
		self.assertEqual([p["index"] for p in res.pages], [0, 1, 2])
		self.assertEqual([p["text"] for p in res.pages], ["# Invoice", "Total 5", ""])
		self.assertIn("## Page 1\n\n# Invoice", res.text)
		self.assertIn("## Page 3", res.text)
		self.assertEqual((res.strategy, res.model), ("ocr", "mistral/mistral-ocr-latest"))

	def test_request_shape(self):
		ocr = MagicMock(return_value=_resp(_page(0, "x")))
		self.run_ep(ocr, pages="1, 3", include_images=True)
		kw = ocr.call_args.kwargs
		self.assertEqual(kw["model"], "mistral/mistral-ocr-latest")
		self.assertEqual(kw["api_key"], "KEY")
		self.assertEqual(kw["pages"], [1, 3])
		self.assertTrue(kw["include_image_base64"])
		self.assertTrue(kw["document"]["document_url"].startswith("data:application/pdf;base64,"))

	def test_defaults_omit_optional_params(self):
		ocr = MagicMock(return_value=_resp(_page(0, "x")))
		self.run_ep(ocr)
		kw = ocr.call_args.kwargs
		self.assertNotIn("pages", kw)
		self.assertNotIn("include_image_base64", kw)

	def test_bad_pages_string_ignored(self):
		ocr = MagicMock(return_value=_resp(_page(0, "x")))
		res = self.run_ep(ocr, pages="one,two")
		self.assertTrue(res.success)
		self.assertNotIn("pages", ocr.call_args.kwargs)

	def test_empty_pages_is_empty_success(self):
		for resp in (_resp(), types.SimpleNamespace(pages=None), types.SimpleNamespace()):
			res = self.run_ep(MagicMock(return_value=resp))
			self.assertTrue(res.success)
			self.assertEqual((res.text, res.pages), ("", []))

	def test_none_markdown_becomes_empty(self):
		res = self.run_ep(MagicMock(return_value=_resp(_page(0, None))))
		self.assertEqual(res.pages[0]["text"], "")

	def test_transient_error_retried_then_succeeds(self):
		ocr = MagicMock(side_effect=[RuntimeError("503"), RuntimeError("503"), _resp(_page(0, "ok"))])
		res = self.run_ep(ocr)
		self.assertTrue(res.success)
		self.assertEqual(ocr.call_count, 3)
		self.assertEqual(self.sleep.await_count, 2)

	def test_persistent_error_fails_after_three_attempts(self):
		ocr = MagicMock(side_effect=RuntimeError("invalid provider"))
		res = self.run_ep(ocr)
		self.assertFalse(res.success)
		self.assertIn("OCR endpoint error: invalid provider", res.error)
		self.assertEqual(ocr.call_count, 3)

	def test_timeout_is_a_failure_not_exception(self):
		res = self.run_ep(MagicMock(side_effect=TimeoutError("timed out")))
		self.assertFalse(res.success)
		self.assertIn("timed out", res.error)

	def test_oversize_rejected_without_call(self):
		ocr = MagicMock()
		with patch("os.path.getsize", return_value=oe._MAX_BASE64_FILE_SIZE + 1):
			res = self.run_ep(ocr)
		self.assertFalse(res.success)
		self.assertIn("too large", res.error)
		ocr.assert_not_called()


class TestEndToEndMapping(unittest.TestCase):
	"""Provider -> strategy -> default model, as extract_document composes them."""

	def test_mistral_and_azure_pdf(self):
		for prov, model in (("mistral", "mistral/mistral-ocr-latest"), ("azure", "azure_ai/ocr")):
			strat = oe._determine_strategy("application/pdf", "pdf", prov)
			self.assertEqual(strat, "ocr")
			self.assertEqual(oe._default_model(prov, strat), model)

	def test_mistral_image_uses_vision_model_not_ocr(self):
		strat = oe._determine_strategy("image/png", "png", "mistral")
		self.assertEqual((strat, oe._default_model("mistral", strat)), ("vision", "mistral/mistral-small-latest"))

	def test_azure_image_has_no_default_vision_model(self):
		strat = oe._determine_strategy("image/png", "png", "azure")
		self.assertIsNone(oe._default_model("azure", strat))
