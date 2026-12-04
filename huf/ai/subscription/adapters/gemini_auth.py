"""Methods split out of gemini.py to keep that module within the file-size limit."""

from __future__ import annotations
import json
import re
from dataclasses import dataclass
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
	SubscriptionCLIError,
	SubscriptionError,
	SubscriptionErrorCode,
)
from huf.ai.subscription.transports.base import ExecutionTransport
from huf.ai.subscription.types import AuthChallenge, AuthStatus, SubscriptionTurnRequest, SubscriptionTurnResult


def _now_iso() -> str:
	return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class GeminiAuthMixin:
	async def probe(self, runtime: Any) -> RuntimeCapabilities:
		"""Probe via `gemini --version` (documented flag pattern; exact --version
		output was not captured live — help_output.txt is doc-reconstructed, not a
		verbatim --help/--version transcript).
		"""
		executable = self._executable(runtime)
		cwd = self._stable_cwd(runtime)
		result = await self.transport.run([executable, "--version"], cwd=cwd, timeout=30)
		if result.exit_code != 0:
			raise SubscriptionError(
				SubscriptionErrorCode.CLI_NOT_INSTALLED,
				f"gemini --version failed (exit_code={result.exit_code})",
			)

		# Per plan §58.2/§68.3: cached-token reporting is documented as available for
		# API-key/Vertex auth paths but NOT for Google OAuth (subscription) users —
		# "/stats can still show total token usage" but not cache breakdown. This
		# adapter targets the subscription (Google OAuth) auth path specifically, so
		# supports_cached_usage is hardcoded False here for THAT path, not as a
		# blanket assumption about Gemini usage in general (an API-key-mode adapter
		# variant could set this True). This is capability detection based on the
		# documented auth-path distinction, not a live-verified measurement.
		return RuntimeCapabilities(
			supports_noninteractive=True,
			supports_session_id=True,  # documented explicit --session-id support (plan §17 verified list)
			supports_session_resume=True,  # documented -r/--resume (help_output.txt)
			supports_session_delete=True,  # documented --delete-session (help_output.txt)
			supports_json=True,  # documented --output-format json
			supports_stream_json=True,  # documented --output-format stream-json (plan §17 verified list)
			supports_images=False,  # NOT DOCUMENTED in fetched docs; see run_turn()
			supports_usage=True,  # plan §17 lists "token usage" as verified-documented
			supports_cached_usage=False,  # Google OAuth/subscription path only; see comment above
			supports_reasoning_summary=True,  # plan §17: "assistant thoughts/reasoning summaries when available"
			supports_mcp=True,  # documented `gemini mcp add/list/remove`, --allowed-mcp-server-names
			supports_model_selection=False,  # NOT confirmed in fetched docs/fixtures for this adapter; leave conservative
			supports_tool_restriction=True,  # documented deny-rule policy engine (plan §15.5), exact flag NOT LIVE-VERIFIED
			requires_stable_cwd=True,  # plan §17.1 — mandatory
			automation_supported=True,
		)

	async def check_auth(self, runtime: Any) -> AuthStatus:
		"""Check auth status.

		Per `auth_status.meta.md`/`auth_status.txt` (SYNTHETIC, doc-derived): the
		fetched Gemini CLI docs do not describe a dedicated machine-readable
		"auth status" command distinct from a full CLI run (unlike `claude auth
		status` or `codex login status`, which are both real, documented, and
		distinct commands per the sibling Claude/Codex fixtures). Documented text
		states headless mode "will use your existing authentication method, if an
		existing authentication credential is cached" — implying there is no
		separate status probe endpoint.

		Honest gap, not invented: this method therefore performs a trivial
		non-interactive call and infers authentication from its outcome, rather than
		querying a dedicated status flag. This is a documented-absence workaround,
		not a confirmed API. NOT LIVE-VERIFIED: the exact exit code / stderr text
		Gemini emits for "not authenticated" in headless mode.
		"""
		executable = self._executable(runtime)
		cwd = self._stable_cwd(runtime)
		try:
			result = await self.transport.run(
				[executable, "-p", "hi", "--output-format", "json", *self._policy_argv()],
				cwd=cwd,
				timeout=30,
			)
		except Exception as exc:  # noqa: BLE001 - transport-level failure, not an auth signal
			raise SubscriptionError(
				SubscriptionErrorCode.RUNTIME_UNREACHABLE,
				f"transport error while probing gemini auth: {exc}",
			) from exc

		checked_at = _now_iso()
		if result.exit_code == 0:
			return AuthStatus(
				state="ready",
				account_hint=None,  # not exposed by any documented non-interactive output
				method=None,  # cannot distinguish OAuth vs API key vs Vertex without a dedicated status call
				message="Non-interactive probe call succeeded (no dedicated auth-status command is documented)",
				checked_at=checked_at,
			)

		return AuthStatus(
			state="required",
			account_hint=None,
			method=None,
			message=(
				"Non-interactive probe call failed; treating as unauthenticated because no dedicated "
				f"auth-status command is documented for gemini (exit_code={result.exit_code}). "
				"NOT LIVE-VERIFIED: exact failure signature for a logged-out gemini CLI."
			),
			checked_at=checked_at,
		)

	async def begin_auth(self, runtime: Any) -> AuthChallenge:
		"""Gemini's documented auth flow is interactive browser OAuth ("Sign in with
		Google") launched from an interactive `gemini` invocation, per
		authentication.mdx (see auth_status.txt). Per plan §68.3, HUF must not assume
		a fresh Google OAuth login can always be initiated from a totally
		non-interactive headless process; there is also a documented user-code/manual
		authorization path when browser launch is suppressed in an interactive
		terminal.

		NOT LIVE-VERIFIED: this adapter cannot currently drive that interactive flow
		programmatically (no PTY/TUI automation is wired here — see plan §19, deferred).
		Surface this as a requires_huf_input challenge describing the manual steps
		rather than inventing a device-code polling protocol that isn't documented.
		"""
		return AuthChallenge(
			challenge_id=f"gemini-manual-{runtime.name if hasattr(runtime, 'name') else 'unknown'}",
			provider="gemini",
			mode="manual",
			verification_url=None,
			user_code=None,
			requires_huf_input=True,
			prompt=(
				"Gemini CLI requires an interactive Google OAuth sign-in (or GEMINI_API_KEY / Vertex "
				"credentials). Run `gemini` interactively on the runtime host and complete 'Sign in with "
				"Google', or configure GEMINI_API_KEY / Vertex Application Default Credentials. HUF cannot "
				"drive this flow non-interactively; NOT LIVE-VERIFIED whether a headless device-code path exists."
			),
			expires_at=None,
			poll_supported=False,
		)

	async def submit_auth_input(self, runtime: Any, challenge_id: str, value: str) -> AuthStatus:
		raise SubscriptionError(
			SubscriptionErrorCode.AUTH_CHALLENGE_FAILED,
			"Gemini adapter does not support submitting auth input non-interactively; "
			"no documented mechanism exists for this (see begin_auth)",
		)

	async def poll_auth(self, runtime: Any, challenge_id: str) -> AuthStatus:
		raise SubscriptionError(
			SubscriptionErrorCode.AUTH_CHALLENGE_FAILED,
			"Gemini adapter does not support polling auth challenges; poll_supported is False",
		)

	async def create_session(self, request: SubscriptionTurnRequest) -> ProviderSession:
		"""Gemini sessions are auto-created/auto-saved on first turn (plan §17,
		"sessions auto-save"), and `--session-id` is documented as available for
		explicit session-id assignment (plan §17 verified list; help_output.meta.md
		item 1 flags exact flag spelling as unconfirmed). This adapter generates a
		UUID up front (matching the idempotency pattern noted for Claude in
		STAGE0_SPIKE_SUMMARY.md for `--session-id`) so callers have a stable
        provider_session_id before the first turn runs.

		NOT LIVE-VERIFIED: whether `--session-id <uuid>` on first invocation actually
		pins that UUID as the session identifier for Gemini specifically, since no
		worked example of the JSON response body was found (create_session.meta.md).
		The identifier is still returned here as the best-effort session handle; the
		actual first `run_turn` call is responsible for reconciling it against
		whatever the CLI reports back (see `_parse_turn_output`).
		"""
		import uuid

		session_id = str(uuid.uuid4())
		return ProviderSession(session_id=session_id, created_at=_now_iso())

	async def validate_session(self, runtime: Any, session_id: str) -> SessionStatus:
		"""No dedicated single-session lookup command is documented; `--list-sessions`
		is documented as a text-mode listing (help_output.txt), not JSON, and no
		worked example of its output being machine-parseable beyond the display
		format `1. Fix bug in auth (2 days ago) [a1b2c3d4]` was found.

		Best-effort: run `--list-sessions` and substring-match the session id's
		short form against the output. NOT LIVE-VERIFIED: exact list-sessions text
		format, whether short ids collide, or whether this command requires the
		same stable cwd as everything else (assumed yes, per plan §17.1).
		"""
		executable = self._executable(runtime)
		cwd = self._stable_cwd(runtime)
		try:
			result = await self.transport.run([executable, "--list-sessions"], cwd=cwd, timeout=30)
		except Exception as exc:  # noqa: BLE001
			raise SubscriptionError(
				SubscriptionErrorCode.RUNTIME_UNREACHABLE,
				f"transport error while listing gemini sessions: {exc}",
			) from exc

		if result.exit_code != 0:
			return SessionStatus(exists=False, detail=f"--list-sessions failed (exit_code={result.exit_code})")

		short_id = session_id[:8] if len(session_id) >= 8 else session_id
		exists = short_id.lower() in result.stdout.lower() or session_id.lower() in result.stdout.lower()
		return SessionStatus(
			exists=exists,
			detail="matched via --list-sessions text output (NOT LIVE-VERIFIED format)" if exists else None,
		)

	async def delete_session(self, runtime: Any, session_id: str) -> DeleteSessionResult:
		"""Delete a session via `--delete-session` (plan §17.2, help_output.txt).

		Discrepancy note: help_output.txt documents `--delete-session <INDEX>`
		(an index number from --list-sessions), while plan §17.2 describes deletion
		by `<id>`. NOT LIVE-VERIFIED which form the real CLI accepts (an index, a
		UUID, or both) — this passes `session_id` through as-is and treats any
		non-zero exit as a soft cleanup failure rather than guessing a translation.

		Per plan §17.2: "If deletion fails, HUF should still finish the run but
		record cleanup failure for operational visibility." This method therefore
		NEVER raises on cleanup failure — it logs (via the returned detail-bearing
		result upstream) and returns cleanup_status="cleanup_failed" instead.
		"""
		executable = self._executable(runtime)
		try:
			cwd = self._stable_cwd(runtime)
		except SubscriptionError:
			# Even a missing stable cwd must not fail the overall run per §17.2 -
			# treat as a cleanup failure, not a raised exception.
			return DeleteSessionResult(cleanup_status="cleanup_failed")

		try:
			result = await self.transport.run(
				[executable, "--delete-session", session_id], cwd=cwd, timeout=30
			)
		except Exception:  # noqa: BLE001 - never raise on cleanup failure, per plan §17.2
			return DeleteSessionResult(cleanup_status="cleanup_failed")

		if result.exit_code == 0:
			return DeleteSessionResult(cleanup_status="deleted")
		return DeleteSessionResult(cleanup_status="cleanup_failed")
