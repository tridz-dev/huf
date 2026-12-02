"""Profiles in ~/.config/huf/config.toml (0600); keys in the OS keyring when available."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # py3.10
    import tomli as tomllib  # type: ignore

SERVICE = "huf-cli"
DEFAULT_PROFILE = "default"


def config_path() -> Path:
    env = os.environ.get("HUF_CONFIG")
    if env:
        return Path(env)
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "huf" / "config.toml"


def _keyring():
    if os.environ.get("HUF_NO_KEYRING"):
        return None
    try:
        import keyring
        from keyring.errors import KeyringError  # noqa: F401

        return keyring
    except Exception:
        return None


def _q(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def load() -> dict:
    p = config_path()
    try:
        return tomllib.loads(p.read_text())
    except FileNotFoundError:
        return {}


def save(data: dict) -> None:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    if data.get("current"):
        lines.append(f"current = {_q(data['current'])}\n")
    for name, prof in sorted((data.get("profiles") or {}).items()):
        lines.append(f"\n[profiles.{_q(name)}]")
        for k, v in prof.items():
            lines.append(f"{k} = {_q(str(v))}")
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    os.chmod(p, 0o600)


@dataclass
class Resolved:
    profile: str
    site: str | None
    api_key: str | None
    key_source: str  # env | keyring | file | none


def resolve(profile: str | None = None, site: str | None = None) -> Resolved:
    data = load()
    name = profile or os.environ.get("HUF_PROFILE") or data.get("current") or DEFAULT_PROFILE
    prof = (data.get("profiles") or {}).get(name, {})
    site = site or os.environ.get("HUF_SITE") or prof.get("site")
    key, src = os.environ.get("HUF_API_KEY"), "env"
    if not key:
        kr = _keyring()
        if kr:
            try:
                key, src = kr.get_password(SERVICE, name), "keyring"
            except Exception:
                key = None
    if not key and prof.get("api_key"):
        key, src = prof["api_key"], "file"
    return Resolved(name, site, key or None, src if key else "none")


def store_profile(name: str, site: str, api_key: str) -> str:
    """Persist a profile; returns where the key was stored (keyring|file)."""
    data = load()
    prof = {"site": site.rstrip("/")}
    where = "file"
    kr = _keyring()
    if kr:
        try:
            kr.set_password(SERVICE, name, api_key)
            where = "keyring"
        except Exception:
            where = "file"
    if where == "file":
        prof["api_key"] = api_key
    data.setdefault("profiles", {})[name] = prof
    data["current"] = name
    save(data)
    return where


def remove_profile(name: str) -> bool:
    data = load()
    existed = name in (data.get("profiles") or {})
    data.get("profiles", {}).pop(name, None)
    if data.get("current") == name:
        data["current"] = next(iter(data.get("profiles") or {}), None)
    kr = _keyring()
    if kr:
        try:
            kr.delete_password(SERVICE, name)
        except Exception:
            pass
    if existed:
        save(data)
    return existed
