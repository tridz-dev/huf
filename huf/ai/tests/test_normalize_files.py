"""Unit tests for integration._normalize_files (files passed as a JSON string by form-encoded callers).

Run: bench --site <site> run-tests --app huf --module huf.ai.tests.test_normalize_files
"""
import json
import unittest

from huf.ai.agent.integration import _normalize_files

IMG = {"file_id": "abc", "file_url": "/private/files/a.jpg", "filename": "a.jpg", "is_image": 1}


class TestNormalizeFiles(unittest.TestCase):
    def test_list_passes_through(self):
        self.assertEqual(_normalize_files([IMG]), [IMG])

    def test_json_string_is_parsed(self):
        self.assertEqual(_normalize_files(json.dumps([IMG])), [IMG])

    def test_single_dict_wrapped(self):
        self.assertEqual(_normalize_files(IMG), [IMG])

    def test_garbage_dropped(self):
        for bad in (None, "", "not json", 5, ["x", 1], "[\"x\"]"):
            self.assertIsNone(_normalize_files(bad))


class _Stop(Exception):
	pass


class TestEntryPointsNormalizeFiles(unittest.TestCase):
	"""Every entry point taking ``files`` must normalise a JSON string before using it."""

	def _spy(self):
		from unittest.mock import patch

		import huf.ai.agent.integration as integ

		seen = []
		real = integ._normalize_files

		def spy(files):
			seen.append(files)
			out = real(files)
			raise _Stop(out)

		return patch.object(integ, "_normalize_files", spy), seen

	def test_run_agent_sync_normalizes(self):
		import huf.ai.agent.integration as integ

		ctx, seen = self._spy()
		raw = json.dumps([IMG])
		with ctx, self.assertRaises(_Stop) as cm:
			fn = getattr(integ.run_agent_sync, "__wrapped__", integ.run_agent_sync)
			fn(agent_name="x", prompt="p", files=raw)
		self.assertEqual(seen, [raw])
		self.assertEqual(cm.exception.args[0], [IMG])

	def test_execute_agent_run_normalizes(self):
		import huf.ai.agent.integration as integ

		ctx, seen = self._spy()
		raw = json.dumps([IMG])
		with ctx, self.assertRaises(_Stop):
			integ._execute_agent_run("x", "run", "conv", prompt="p", files=raw)
		self.assertEqual(seen, [raw])

	def test_stream_impl_normalizes(self):
		import asyncio

		import huf.ai.agent.integration as integ

		ctx, seen = self._spy()
		raw = json.dumps([IMG])

		async def drive():
			async for _ in integ._run_agent_stream_impl(agent_name="x", prompt="p", files=raw):
				pass

		with ctx, self.assertRaises(_Stop):
			asyncio.run(drive())
		self.assertEqual(seen, [raw])

	def test_unparseable_non_empty_value_logs_warning(self):
		from unittest.mock import MagicMock, patch

		import huf.ai.agent.integration as integ

		log = MagicMock()
		with patch.object(integ.frappe, "logger", return_value=log):
			self.assertIsNone(integ._normalize_files("not json"))
		log.warning.assert_called_once()
