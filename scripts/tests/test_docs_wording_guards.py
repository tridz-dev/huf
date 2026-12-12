"""T0: text lints over tracked docs and the QA READMEs; keeps docs and CLI flags from drifting."""
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FRESH = REPO / "scripts" / "qa" / "freshness"

# Prose that credits tooling or an assistant for repo content. Product docs that discuss
# integrations (for example an ACP client that drives Claude Code) are not matched.
ATTRIBUTION = re.compile(
    r"co-authored-by|generated (?:with|by) (?:claude|an? ai|chatgpt|copilot)|"
    r"(?:written|authored|created|made) (?:by|with) (?:claude|an? ai\b|chatgpt|copilot)|"
    r"\U0001F916 generated", re.I)
ABS_PATH = re.compile(r"/home/ubuntu|/Users/[a-z]|C:\\Users")
# Explicit exceptions for session-local absolute paths: file -> substrings allowed on a matching line.
ABS_PATH_ALLOW = {"scripts/qa/freshness/README.md": ["agent-settings-qa"]}

TRACKED = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True,
                         check=True).stdout.splitlines()
DOCS = [p for p in TRACKED if p.endswith(".md") and (p.startswith("docs/") or (p.startswith("scripts/qa/")))]
QA_READMES = ["scripts/qa/README.md", "scripts/qa/freshness/README.md"]


def read(rel):
    return (REPO / rel).read_text(encoding="utf-8")


class Wording(unittest.TestCase):
    def test_docs_set_is_not_empty(self):
        self.assertGreater(len(DOCS), 10)

    def test_no_assistant_attribution_in_tracked_prose(self):
        bad = [f"{p}:{i}" for p in DOCS + ["README.md", "AGENTS.md", "CONTRIBUTING.md"]
               for i, line in enumerate(read(p).splitlines(), 1) if ATTRIBUTION.search(line)]
        self.assertEqual(bad, [])

    def test_attribution_regex_catches_and_spares(self):
        self.assertTrue(ATTRIBUTION.search("Co-Authored-By: someone"))
        self.assertTrue(ATTRIBUTION.search("Generated with Claude Code"))
        self.assertFalse(ATTRIBUTION.search("Huf drives Claude Code through an ACP adapter"))

    def test_no_session_local_absolute_paths_in_docs(self):
        bad = []
        for p in DOCS:
            allow = ABS_PATH_ALLOW.get(p, [])
            for i, line in enumerate(read(p).splitlines(), 1):
                if ABS_PATH.search(line) and not any(a in line for a in allow):
                    bad.append(f"{p}:{i}: {line.strip()[:80]}")
        self.assertEqual(bad, [])

    def test_abs_path_allowlist_entries_are_still_needed(self):
        for p, allow in ABS_PATH_ALLOW.items():
            self.assertTrue(any(ABS_PATH.search(l) and any(a in l for a in allow) for l in read(p).splitlines()),
                            f"{p} no longer needs its allowlist entry")


class Links(unittest.TestCase):
    def test_relative_markdown_links_in_qa_readmes_resolve(self):
        bad = []
        for rel in QA_READMES:
            base = (REPO / rel).parent
            for target in re.findall(r"\]\(([^)\s]+)\)", read(rel)):
                if re.match(r"[a-z]+:|#", target):
                    continue
                if not (base / target.split("#")[0]).exists():
                    bad.append(f"{rel}: {target}")
        self.assertEqual(bad, [])

    def test_backticked_repo_paths_in_qa_readmes_exist(self):
        bad = []
        for rel in QA_READMES:
            for m in re.findall(r"`((?:scripts|huf|frontend)/[\w./-]+\.(?:py|sh|yaml|txt|md))`", read(rel)):
                if m not in TRACKED:
                    bad.append(f"{rel}: {m}")
        self.assertEqual(bad, [])


class CliDocs(unittest.TestCase):
    @staticmethod
    def help_flags(script):
        out = subprocess.run([sys.executable, str(FRESH / script), "--help"], capture_output=True, text=True).stdout
        return set(re.findall(r"--[a-z][a-z-]*", out))

    def documented(self, script):
        """Flags quoted in backticks on README lines that mention the script."""
        flags = set()
        for line in read("scripts/qa/freshness/README.md").splitlines():
            if script in line:
                for tok in re.findall(r"`([^`]*)`", line):
                    flags |= set(re.findall(r"--[a-z][a-z-]*", tok))
        return flags

    def test_documented_flags_exist_in_argparse(self):
        for script in ("qa_dirty.py", "qa_mark.py"):
            doc = self.documented(script)
            self.assertTrue(doc, f"README documents no flags for {script}")
            self.assertEqual(sorted(doc - self.help_flags(script)), [], script)

    def test_required_flags_are_documented(self):
        self.assertLessEqual({"--strict", "--json", "--head"}, self.documented("qa_dirty.py"))
        self.assertLessEqual({"--commit", "--run", "--evidence", "--level"}, self.documented("qa_mark.py"))

    def test_documented_unittest_command_collects_many_tests(self):
        m = re.search(r"unittest discover -s (\S+) -p \"?([^\"`\s]+)\"?", read("scripts/qa/freshness/README.md"))
        self.assertIsNotNone(m, "README has no unittest discover command")
        start = REPO / m.group(1)
        self.assertTrue(start.is_dir())
        suite = unittest.TestLoader().discover(str(start), pattern=m.group(2), top_level_dir=str(start))
        self.assertGreaterEqual(suite.countTestCases(), 60)


if __name__ == "__main__":
    unittest.main()
