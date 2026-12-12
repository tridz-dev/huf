import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_undefined_names as cun  # noqa: E402


@unittest.skipIf(shutil.which("ruff") is None, "ruff not installed")
class UndefinedNameTests(unittest.TestCase):
    def run_on(self, src):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "huf").mkdir()
            (root / "huf" / "m.py").write_text(src)
            return cun.main(["--root", str(root)])

    def test_missing_import_fails(self):
        self.assertEqual(self.run_on("def f():\n\ttry:\n\t\treturn json.dumps({})\n\texcept Exception:\n\t\treturn None\n"), 1)

    def test_imported_name_passes(self):
        self.assertEqual(self.run_on("import json\n\ndef f():\n\treturn json.dumps({})\n"), 0)


if __name__ == "__main__":
    unittest.main()
