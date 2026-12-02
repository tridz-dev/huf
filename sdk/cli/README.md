# huf-cli

Command line for the Huf public API v1, built on `huf-sdk`.

    pip install -e ../python -e .
    huf auth login --site https://my.site        # device-code login in your browser
    huf agents list
    huf run my-agent -i "hello" --stream
    huf runs list --status failed

Global flags: `--profile`, `--site`, `--json` (default when stdout is not a TTY), `--yes`,
`--non-interactive`, `--timeout`, `--dry-run` (print the request, send nothing).
Environment: `HUF_SITE`, `HUF_API_KEY`, `HUF_PROFILE`, `HUF_CONFIG`.

Profiles live in `~/.config/huf/config.toml` (mode 0600). API keys go to the OS keyring when the
optional `keyring` extra is installed, otherwise into that file.

Exit codes: 0 ok, 1 generic, 2 usage, 3 auth/permission, 4 not found, 5 validation, 6 conflict,
7 timeout, 8 rate limited, 9 run failed, 10 awaiting approval.

Out of scope: bench/site creation and deployment (use frappectl). `huf auth` manages saved profiles only.
