"""Methods split out of claude.py to keep that module within the file-size limit."""

from __future__ import annotations
import json
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from typing import Any
from huf.ai.subscription.adapters.base import (
	DeleteSessionResult,
	ProviderSession,
	SessionStatus,
	SubscriptionCLIAdapter,
)
from huf.ai.subscription.capabilities import RuntimeCapabilities
from huf.ai.subscription.errors import (
	SubscriptionAuthError,
	SubscriptionCLIError,
	SubscriptionError,
	SubscriptionErrorCode,
)
from huf.ai.subscription.types import AuthChallenge, AuthStatus, SubscriptionTurnRequest, SubscriptionTurnResult


_VERSION_RE = re.compile(r"(\d+\.\d+\.\d+)")

def _utcnow_iso() -> str:
	return datetime.now(timezone.utc).isoformat()


class ClaudeAuthMixin:
	async def probe(self, runtime: Any) -> RuntimeCapabilities:
		"""Run `claude --version` and report capabilities confirmed by the real fixtures.

		Flags/behavior cited:
		- supports_json: `--output-format json` (create_session.json / resume_turn.json, both REAL)
		- supports_session_resume: `-r/--resume` (resume_turn.json, REAL; also documented in help_output.txt)
		- supports_session_id: `--session-id <uuid>` (help_output.txt; not exercised live but flag exists)
		- supports_images: LIVE-VERIFIED False is the correct, deliberate value
		  -- not a missing feature. Claude Code has no dedicated image/vision
		  CLI flag; it reads an image by file path using its built-in Read
		  tool. Confirmed live: with no tool restriction, `claude -p "look at
		  /path/to.png..."` correctly describes the image. But with this
		  adapter's actual security posture (`--restricted --tools ""`, see
		  the H5 fix below), the exact same command gets a correct, honest
		  refusal: "I can't view that image. This session doesn't give me any
		  tool that reads local files." The Read tool that would enable vision
		  is the SAME tool that would let the model read
		  `~/.claude/.credentials.json` or any other file on disk -- there is
		  no documented way to scope Read to a single image path. Enabling
		  vision for Claude would therefore reopen the exact class of
		  credential-exfiltration risk that is separately confirmed (and left
		  open, flagged via `filesystem_isolation_verified=False`) on the
		  Codex adapter. Per plan §20.3 ("fail clearly rather than silently
		  dropping the image"), this adapter fails clearly via
		  VISION_UNSUPPORTED rather than trading that security posture away.
		- supports_mcp: True, but ONLY in the "suppress ambient config" sense --
		  `--strict-mcp-config` (help_output.txt) with no `--mcp-config` value
		  makes the CLI ignore ambient project/user MCP servers. This adapter
		  never passes an HUF-generated MCP config.
		- supports_tool_restriction: `--restricted` (help_output.txt) removes
		  command/code-running tools and WebFetch.
		- supports_session_delete: False -- no session-delete command was found
		  anywhere in `claude --help` (see delete_session below).
		"""
		argv = [self._executable(runtime), "--version"]
		result = await self.transport.run(argv, timeout=30)
		if result.timed_out:
			raise SubscriptionCLIError(SubscriptionErrorCode.CLI_PROCESS_TIMEOUT)
		if result.exit_code != 0:
			raise SubscriptionCLIError(
				SubscriptionErrorCode.CLI_NOT_INSTALLED,
				message=self._sanitize(result.stderr or result.stdout),
			)

		version_match = _VERSION_RE.search(result.stdout or "")
		if version_match is None:
			raise SubscriptionCLIError(
				SubscriptionErrorCode.CLI_UNSUPPORTED_VERSION,
				message="Could not parse a version number from `claude --version` output",
			)

		return RuntimeCapabilities(
			supports_noninteractive=True,
			supports_session_id=True,
			supports_session_resume=True,
			supports_session_delete=False,
			supports_json=True,
			supports_stream_json=True,
			supports_images=False,
			supports_usage=True,
			supports_cached_usage=True,
			supports_reasoning_summary=False,
			supports_mcp=True,
			supports_model_selection=True,
			supports_tool_restriction=True,
			requires_stable_cwd=False,
			automation_supported=True,
		)

	async def check_auth(self, runtime: Any) -> AuthStatus:
		"""Run `claude auth status` and parse its JSON output.

		Shape confirmed by fixtures/real/claude/auth_status.json (REAL, sanitized):
		top-level `loggedIn` (bool), `authMethod` (e.g. "claude.ai" = subscription
		OAuth), `apiProvider` (e.g. "firstParty"), `subscriptionType` (e.g. "max").

		NOTE: the logged-out JSON shape was NOT captured live (see
		auth_status.meta.md) -- if `loggedIn` is absent/false or the process exits
		non-zero without JSON, we fall back to state="unknown"/"required"
		rather than guessing an unverified shape.
		"""
		argv = [self._executable(runtime), "auth", "status"]
		result = await self.transport.run(argv, timeout=30)
		checked_at = _utcnow_iso()

		data: dict[str, Any] | None = None
		stripped = (result.stdout or "").strip()
		if stripped:
			try:
				parsed = json.loads(stripped)
				if isinstance(parsed, dict):
					data = parsed
			except json.JSONDecodeError:
				data = None

		if data is None:
			return AuthStatus(
				state="unknown",
				account_hint=None,
				method=None,
				message=self._sanitize(result.stderr or result.stdout),
				checked_at=checked_at,
			)

		logged_in = bool(data.get("loggedIn"))
		return AuthStatus(
			state="ready" if logged_in else "required",
			account_hint=data.get("email") or data.get("orgName"),
			method=data.get("authMethod"),
			message=f"apiProvider={data.get('apiProvider')} subscriptionType={data.get('subscriptionType')}",
			checked_at=checked_at,
		)

	async def begin_auth(self, runtime: Any) -> AuthChallenge:
		"""Initiate an interactive login flow.

		NOT LIVE-VERIFIED -- verify against a real logout/re-login before
		shipping (plan §75.7 / Stage 12 manual follow-up). The spike never logged
		out the real, in-use account (see auth_status.meta.md), so no live
		`claude auth login` (or similar) transcript exists. `claude --help`
		documents an `auth` command ("Manage authentication") and a `setup-token`
		command ("Set up a long-lived authentication token (requires Claude
		subscription)") but not their sub-flag output shape.

		Best-effort structured version: run `claude auth login`, and if a URL
		appears in stdout/stderr, surface it as verification_url with
		requires_huf_input=True (assume a device/browser code flow, mirroring the
		industry-standard OAuth device flow other subscription CLIs use).
		"""
		argv = [self._executable(runtime), "auth", "login"]
		result = await self.transport.run(argv, timeout=30)

		combined = f"{result.stdout or ''}\n{result.stderr or ''}"
		url_match = re.search(r"https?://\S+", combined)
		code_match = re.search(r"\b([A-Z0-9]{4}-[A-Z0-9]{4})\b", combined)

		return AuthChallenge(
			challenge_id=str(uuid.uuid4()),
			provider="claude",
			mode="browser",
			verification_url=url_match.group(0) if url_match else None,
			user_code=code_match.group(1) if code_match else None,
			requires_huf_input=True,
			prompt=self._sanitize(combined.strip()) or "Complete Claude Code login in a browser",
			expires_at=None,
			poll_supported=True,
		)

	async def submit_auth_input(self, runtime: Any, challenge_id: str, value: str) -> AuthStatus:
		"""Submit a code/approval to an active login challenge.

		NOT LIVE-VERIFIED -- verify against a real logout/re-login before
		shipping (plan §75.7 / Stage 12). Best effort: Claude's browser-based
		device flow does not take further HUF-relayed input once
		`claude auth login` has printed its URL/code (the person approves in the
		browser directly); this simply re-checks auth status.
		"""
		return await self.check_auth(runtime)

	async def poll_auth(self, runtime: Any, challenge_id: str) -> AuthStatus:
		"""Poll for completion of a login challenge.

		NOT LIVE-VERIFIED -- verify against a real logout/re-login before
		shipping (plan §75.7 / Stage 12). Best effort: re-run `claude auth
		status` and let the caller compare state transitions across polls.
		"""
		return await self.check_auth(runtime)

	async def logout(self, runtime: Any) -> None:
		"""NOT LIVE-VERIFIED -- best-effort `claude auth logout`.

		`claude --help`'s `auth` subcommand is documented only as "Manage
		authentication" with no exhaustive sub-flag listing captured live.
		"""
		argv = [self._executable(runtime), "auth", "logout"]
		await self.transport.run(argv, timeout=30)
