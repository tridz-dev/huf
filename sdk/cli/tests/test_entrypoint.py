import subprocess
import sys


def test_module_entrypoint_version():
    out = subprocess.run([sys.executable, "-m", "huf_cli.main", "--version"], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.strip() == "0.1.0"
