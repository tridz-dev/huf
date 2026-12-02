import subprocess
import sys


def test_module_entrypoint_version():
    out = subprocess.run([sys.executable, "-m", "huf_cli.main", "--version"], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.strip() == "0.1.0"


def test_timeout_exit_code_from_cause():
    import httpx
    from huf_sdk.errors import HufConnectionError

    from huf_cli.output import TIMEOUT, exit_code_for

    exc = HufConnectionError("ReadTimeout")
    exc.__cause__ = httpx.ReadTimeout("")
    assert exit_code_for(exc) == TIMEOUT
    assert exit_code_for(HufConnectionError("ConnectError")) == 1
