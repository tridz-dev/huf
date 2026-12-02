import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]


def test_repo_layout_allows_sdk_but_not_junk():
    script = str(ROOT / "scripts/check_repo_layout.py")
    ok = subprocess.run([sys.executable, script, "sdk/python/pyproject.toml", "sdk/python/huf_sdk/client.py"])
    assert ok.returncode == 0
    bad = subprocess.run([sys.executable, script, "sdk/python/x/__pycache__/a.pyc", "sdk/python/MASTER_PLAN.md"],
                         capture_output=True)
    assert bad.returncode == 1
