# CLI (`huf-cli`)

```bash
pip install huf-cli
huf auth login --site https://my.site     # device-code login
huf agents list
huf run my-agent -i "hello" --stream
huf runs list --status failed
```

Global flags: `--profile`, `--site`, `--json` (default when stdout is not a TTY), `--yes`, `--non-interactive`, `--timeout`, `--dry-run`.
Environment: `HUF_SITE`, `HUF_API_KEY`, `HUF_PROFILE`, `HUF_CONFIG`.

Profiles live in `~/.config/huf/config.toml` (mode 0600); keys go to the OS keyring when the `keyring` extra is installed.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | ok |
| 1 | generic error |
| 2 | usage |
| 3 | auth/permission |
| 4 | not found |
| 5 | validation |
| 6 | conflict |
| 7 | timeout |
| 8 | rate limited |
| 9 | run failed |
| 10 | awaiting approval |

Bench/site creation and deployment are out of scope (use frappectl).
