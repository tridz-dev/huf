"""Retarget the preserved disposable trial fixture to this RTS run."""
from __future__ import annotations

import os
import re
import runpy
from pathlib import Path

SOURCE = Path(
    "/home/ubuntu/rts/wt/20261208-library-huf-native-02/trial/setup_trial.py"
)
RUN = "20261208-library-huf-admin-01"
BENCH = "/home/ubuntu/rts/frappe/benches/libraryhufadmin01"
SITE = "libraryhufadmin01.localhost"
DESTINATION = Path(f"/home/ubuntu/rts/runs/{RUN}/setup_trial.py")


def retarget(source: str) -> str:
    replacements = {
        "RUN": RUN,
        "BENCH": BENCH,
        "SITE": SITE,
    }
    for name, value in replacements.items():
        source, count = re.subn(
            rf"^{name}\s*=.*$",
            f'{name} = {value!r}',
            source,
            count=1,
            flags=re.MULTILINE,
        )
        if count != 1:
            raise RuntimeError(f"Could not retarget {name}")
    return source


def main() -> None:
    os.environ["USE_LLM_SECRETS_DIR"] = f"/home/ubuntu/rts/secrets/{RUN}"
    secrets_dir = Path(os.environ["USE_LLM_SECRETS_DIR"])
    for env_file in secrets_dir.glob("*.env"):
        for line in env_file.read_text().splitlines():
            if line and not line.startswith("#") and "=" in line:
                name, value = line.split("=", 1)
                os.environ[name] = value.strip().strip("\"\'")
    DESTINATION.write_text(retarget(SOURCE.read_text()))
    DESTINATION.chmod(0o600)
    os.chdir(BENCH)
    runpy.run_path(str(DESTINATION), run_name="__main__")


if __name__ == "__main__":
    main()
