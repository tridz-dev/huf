# Validation evidence — 2026-12-07

Lane: `/home/ubuntu/Code/Huf/huf-deskai-integration`

## Environment

- Requested interpreter exists and is executable: `/home/ubuntu/frappe/benches/drint1/env/bin/python`
- Its Python version (from pytest output): 3.14.10
- `ruff` is not installed in that interpreter (`python -m ruff` reports `No module named ruff`). Standalone `/home/ubuntu/.local/bin/ruff` version 0.8.6 is available and was used for the requested lint check.

## Focused tests

Command:

```text
/home/ubuntu/frappe/benches/drint1/env/bin/python -m pytest huf/ai/deskai/tests/test_studio_authoring.py huf/ai/deskai/tests/test_app_blueprint_api.py huf/ai/deskai/tests/test_agent_tools.py
```

Exit: `0`

Output:

```text
============================= test session starts ==============================
platform linux -- Python 3.14.10, pytest-9.2.0, pluggy-1.7.0
rootdir: /home/ubuntu/Code/Huf/huf-deskai-integration
configfile: pyproject.toml
plugins: anyio-4.16.0, platformdirs-4.14.9
collected 31 items

huf/ai/deskai/tests/test_studio_authoring.py ..                          [  6%]
huf/ai/deskai/tests/test_app_blueprint_api.py ..                         [ 12%]
huf/ai/deskai/tests/test_agent_tools.py ...........................      [100%]

============================== 31 passed in 2.09s ==============================
```

## Ruff

Command:

```text
/home/ubuntu/.local/bin/ruff check huf/ai/deskai/tools/declarations.py huf/ai/deskai/tools/propose_tools.py huf/ai/deskai/app_builder huf/ai/deskai/studio_authoring huf/ai/deskai/tests/test_app_blueprint_api.py huf/ai/deskai/tests/test_studio_authoring.py
```

Exit: `0`

Output: `All checks passed!`

The initial attempt with the requested Python interpreter failed environmentally: `/home/ubuntu/frappe/benches/drint1/env/bin/python -m ruff ...` exited `1` with `/home/ubuntu/frappe/benches/drint1/env/bin/python: No module named ruff`.

## Repository standards

Command: `python3 scripts/run_standards.py`

Exit: `0`

Output:

```text
Error processing line 1 of /usr/lib/python3/dist-packages/distutils-precedence.pth:

  Traceback (most recent call last):
    File "<frozen site>", line 219, in addpackage
    File "<string>", line 1, in <module>
  AttributeError: module '_distutils_hack' has no attribute 'add_shim'

Remainder of file ignored

GUARD      STATUS  TIME
file-size  PASS    4.12s
api-calls  PASS    5.81s
ui-drift   PASS    1.17s
whitelist  PASS    4.65s
ui-parity  PASS    4.93s
```

The startup warning is environmental; every standards guard passed. No test or standards failures were observed, so there are no existing failures to distinguish from regressions in this validation lane.
