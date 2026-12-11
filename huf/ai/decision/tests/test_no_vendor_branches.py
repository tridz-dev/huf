"""Static guards for contract rules 1 and 3: no vendor branches and no stray litellm imports."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_LITELLM = {"transports/litellm_sdk.py"}
VENDORS = ("openai", "cloudflare", "perplexity", "gemini", "laya", "typesafe", "azure", "microsoft", "clef", "luna", "vllm", "openrouter")
BRANCH = re.compile(r"""(?:==|!=|\bin\b)\s*\(?\s*['"](%s)\b""" % "|".join(VENDORS), re.I)
LITELLM_IMPORT = re.compile(r"^\s*(?:import litellm|from litellm\b)", re.M)


def sources(skip_tests=True):
	for path in ROOT.rglob("*.py"):
		rel = path.relative_to(ROOT).as_posix()
		if rel.startswith("tests/") or rel.startswith("catalog/"):
			continue
		yield rel, path.read_text()


class TestGuards(unittest.TestCase):
	def test_no_vendor_string_branches_outside_catalog(self):
		offenders = [f"{rel}:{m.group(0)}" for rel, text in sources() for m in BRANCH.finditer(text)]
		self.assertEqual(offenders, [])

	def test_litellm_imported_only_by_sdk_transport(self):
		offenders = [rel for rel, text in sources() if rel not in ALLOWED_LITELLM and LITELLM_IMPORT.search(text)]
		self.assertEqual(offenders, [])
