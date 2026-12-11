"""Gemini CLI subscription adapter.

IMPORTANT PROVENANCE NOTE (read before touching this file)
============================================================

The Gemini CLI was NOT installed or authenticated in the environment that ran the
Stage 0 fixture-capture spike (see
`huf/ai/tests/subscription/fixtures/real/gemini/*.meta.md` and
`STAGE0_SPIKE_SUMMARY.md` at the workspace track root). Every fixture in that
directory is DOC-DERIVED or an explicit SYNTHETIC placeholder, not a captured live
run. Unlike the sibling `claude`/`codex` fixtures, none of the Gemini fixtures are
real stdout.

Every behavioral claim below is annotated as either:
  - "per docs" / "documented" — traceable to the fetched Gemini CLI documentation
    pages cited in the fixtures (cli-reference.md, session-management.md,
    authentication.mdx), but NOT independently confirmed against a live binary, or
  - "NOT LIVE-VERIFIED" — inferred/best-effort, with no doc or live source, and must
    be re-checked in Stage 12 (a later manual live-testing pass; not part of this
    task) before this adapter is trusted in production.

Do not upgrade any of these comments to "confirmed" without an actual live capture.
"""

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
from huf.ai.subscription.adapters.gemini_auth import GeminiAuthMixin

_UUID_RE = re.compile(
	r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

# Matches common credential/token shapes that a CLI's stderr/stdout might
# echo back verbatim (e.g. from an underlying HTTP client's error message):
# `Authorization: Bearer <token>`, an Anthropic/OpenAI-style `sk-...` secret
# key, a Google OAuth `ya29....` access token, or an `api_key=`/
# `access_token:`-style assignment. Kept identical to claude.py's
# `_SECRET_VALUE_RE` (Track-Item: T-T6) so both adapters redact the same
# secret shapes before CLI error text is surfaced via `auth_reason`/`events`.
_SECRET_VALUE_RE = re.compile(
	r"(?i)"
	r"bearer\s+[a-z0-9._\-]{10,}"
	r"|sk-[a-z0-9_\-]{10,}"
	r"|ya29\.[a-z0-9._\-]{10,}"
	r"|(?:api[_-]?key|access[_-]?token|auth[_-]?token|secret)\s*[=:]\s*[\"']?[a-z0-9._\-]{8,}[\"']?"
)


@dataclass(frozen=True, slots=True)
class _ParsedTurnOutput:
	"""Defensively-extracted fields from a Gemini `--output-format json` payload.

	See `_parse_turn_output` for why this exists: the Stage 0 spike found no worked
	example of the actual response schema anywhere in the fetched docs
	(`create_session.meta.md`, `resume_turn.meta.md` both flag this as the single
	highest-priority unresolved gap). This shape is a best-effort guess, not a
	confirmed contract.
	"""

	final_text: str | None
	session_id: str | None
	usage: dict[str, Any]
	reasoning_summary: str | None


class GeminiAdapter(GeminiAuthMixin, SubscriptionCLIAdapter):
	"""Adapter for the Gemini CLI subscription (Google OAuth) provider.

	Passthrough constraint (inherited from SubscriptionCLIAdapter): this adapter
	must never construct system-prompt content from HUF Agent instructions, never
	attach HUF conversation history, and never expose HUF tool schemas/MCP config to
	the Gemini CLI. Only the current turn's `text`/`files` from SubscriptionTurnRequest
	are ever placed into the CLI invocation.
	"""

	# Per plan §15.5: "The runtime should ship/use a HUF-specific noninteractive
	# policy that denies native shell/editing tools by default and permits only
	# explicitly approved HUF MCP tools where enabled." The fixtures
	# (help_output.txt) document `--allowed-mcp-server-names` and `gemini mcp *`
	# subcommands for MCP allow-listing, but do NOT document a specific flag/file
	# format for a *deny* policy targeting native shell/edit tools.
	#
	# NOT LIVE-VERIFIED: confirm the exact deny-policy flag/file format (e.g. a
	# `--allowed-tools`/`--core-tools`/settings.json `tools.exclude` style key) against
	# a real Gemini CLI before shipping. `--allowed-mcp-server-names ""` (empty list)
	# is used here as the best-effort default-deny posture for MCP servers, since it
	# is the one allow/deny-shaped flag actually documented in the fixtures; it does
	# not address native shell/edit tools at all, which remains an open gap.
	_DEFAULT_DENY_MCP_SERVERS_FLAG = "--allowed-mcp-server-names"
	_DEFAULT_DENY_MCP_SERVERS_VALUE = ""

	def __init__(self, transport: ExecutionTransport) -> None:
		super().__init__(transport)

	# ------------------------------------------------------------------
	# Working directory (plan §17.1)
	# ------------------------------------------------------------------

	def _stable_cwd(self, runtime: Any) -> str:
		"""Return the runtime's stable working directory.

		CORRECTNESS REQUIREMENT, not a nice-to-have (plan §17.1): Gemini CLI stores
		sessions keyed by a hash of the project/working directory
		(`docs/cli/session-management.md`, per fixtures). This adapter MUST always
		invoke `gemini` with the exact same `cwd` for a given runtime, taken from
		`runtime.working_directory`. Any change to that value is a runtime-identity
		change from Gemini's point of view — a session created under one cwd cannot
		reliably be resumed from another, so callers must never vary this per-call.
		"""
		cwd = getattr(runtime, "working_directory", None)
		if not cwd or not str(cwd).strip():
			raise SubscriptionError(
				SubscriptionErrorCode.RUNTIME_PERMISSION_DENIED,
				"Gemini runtime requires a stable working_directory (plan §17.1); none configured",
			)
		return str(cwd)

	def _executable(self, runtime: Any) -> str:
		executable = getattr(runtime, "cli_path", None)
		return str(executable) if executable else "gemini"

	def _policy_argv(self) -> list[str]:
		"""Best-effort HUF noninteractive deny-policy flags (plan §15.5).

		NOT LIVE-VERIFIED — see class docstring comment above `_DEFAULT_DENY_MCP_SERVERS_FLAG`.
		"""
		return [self._DEFAULT_DENY_MCP_SERVERS_FLAG, self._DEFAULT_DENY_MCP_SERVERS_VALUE]

	# ------------------------------------------------------------------
	# probe()
	# ------------------------------------------------------------------

	# ------------------------------------------------------------------
	# check_auth()
	# ------------------------------------------------------------------

	# ------------------------------------------------------------------
	# Auth challenge flow
	# ------------------------------------------------------------------

	# ------------------------------------------------------------------
	# Session lifecycle
	# ------------------------------------------------------------------

	# ------------------------------------------------------------------
	# Best-effort error classification (H9, Track-Item: fix-gemini-h3-h9)
	# ------------------------------------------------------------------

	# NOT LIVE-VERIFIED: Gemini's exact logout/auth-failure stderr text and exit
	# code were never captured (Stage 0 spike had no installed/authenticated
	# Gemini CLI — see class docstring). No fixture documents what a logged-out
	# `gemini -p ... --output-format json` invocation actually prints. This is a
	# best-effort keyword classifier only, modeled on the sibling claude.py
	# adapter's `_classify_stderr` (which IS confirmed-working per the review),
	# not a verified Gemini-specific contract. Re-check against a live capture
	# in Stage 12 before trusting the exact keyword list.
	_AUTH_FAILURE_MARKERS = ("auth", "login", "unauthorized", "credential")

	def _classify_stderr(self, stderr_text: str) -> SubscriptionErrorCode:
		"""Best-effort classification of a Gemini CLI stderr failure.

		NOT LIVE-VERIFIED (see `_AUTH_FAILURE_MARKERS` above): checks stderr text
		case-insensitively for auth/login/unauthorized/credential-shaped keywords
		and classifies a match as AUTH_REQUIRED so `executor.py::_extract_error_code`
		can park the run for re-authentication instead of failing it outright
		(matching the working pattern in claude.py's `_classify_stderr` ->
		AUTH_REQUIRED path). Anything else is classified as a generic CLI failure.
		"""
		lowered = (stderr_text or "").lower()
		if any(marker in lowered for marker in self._AUTH_FAILURE_MARKERS):
			return SubscriptionErrorCode.AUTH_REQUIRED
		return SubscriptionErrorCode.CLI_PROCESS_FAILED

	@staticmethod
	def _sanitize(text: str | None, *, max_len: int = 2000) -> str | None:
		"""Bound CLI error text before it is surfaced via `auth_reason`/`events`."""
		if not text:
			return None
		text = text.strip()
		if not text:
			return None
		text = _SECRET_VALUE_RE.sub("<redacted>", text)
		if len(text) > max_len:
			text = text[:max_len] + "...(truncated)"
		return text

	# ------------------------------------------------------------------
	# run_turn()
	# ------------------------------------------------------------------

	async def run_turn(self, runtime: Any, request: SubscriptionTurnRequest) -> SubscriptionTurnResult:
		"""Execute one turn via `gemini -p ... --output-format json [-r <id>]`.

		Flags cited from help_output.txt (doc-reconstructed, NOT a verbatim --help
		transcript per help_output.meta.md item 1):
		  - `-p, --prompt <TEXT>`               non-interactive prompt text
		  - `-o, --output-format <json>`        JSON output mode
		  - `-r, --resume <latest|INDEX|UUID>`  session resume, used with request.provider_session_id
		  - `--session-id` for explicit session id assignment on first turn (plan §17
		    verified-list item; exact flag spelling per help_output.meta.md item 1 is
		    NOT LIVE-VERIFIED)

		Passthrough constraint: argv below carries ONLY request.text and staged
		request.files — no HUF system prompt, conversation history, tool schema, or
		MCP config derived from HUF's Agent system is ever added.
		"""
		if request.files and not (await self.probe(runtime)).supports_images:
			raise SubscriptionError(
				SubscriptionErrorCode.VISION_UNSUPPORTED,
				"Gemini adapter: no documented image/multimodal flag was found in the fetched CLI docs "
				"(help_output.meta.md item 4); files were supplied but cannot be passed through",
			)

		executable = self._executable(runtime)
		cwd = self._stable_cwd(runtime)

		argv = [executable]
		if request.provider_session_id:
			argv += ["-r", request.provider_session_id]
		else:
			# H3 fix (review finding, Track-Item: fix-gemini-h3-h9): help_output.txt
			# (fixtures/real/gemini/help_output.txt) documents `--session-id` NOWHERE --
			# the only session-management flags it lists are `-r/--resume
			# <latest|INDEX|SESSION_UUID>`, `--list-sessions`, and `--delete-session
			# <INDEX>`. There is no documented way to pre-assign a session id for a
			# brand-new session (unlike Claude, where `--session-id` on first
			# invocation is confirmed-documented). Passing `--session-id ""` here was
			# the bug: it sent an EMPTY STRING as the flag value on every new-session
			# turn instead of either omitting the flag or generating a real id.
			#
			# Fix: omit any session-id flag entirely for a new session and let Gemini
			# generate its own session id. The resulting id is recovered from the
			# turn's JSON response by `_parse_turn_output` (which already tries
			# several plausible key names: `session_id`/`sessionId`/`session`/
			# `session_uuid`) and returned as `SubscriptionTurnResult.provider_session_id`.
			pass
		if request.model_override:
			# NOT LIVE-VERIFIED: no documented model-selection flag was found in the
			# fetched docs/fixtures for this adapter; supports_model_selection is
			# False in probe(). Fail loudly rather than silently ignoring an
			# explicit override.
			raise SubscriptionError(
				SubscriptionErrorCode.MODEL_UNAVAILABLE,
				"Gemini adapter: model_override requested but no model-selection flag is documented/verified",
			)
		argv += ["-p", request.text, "-o", "json"]
		argv += self._policy_argv()

		try:
			result = await self.transport.run(argv, cwd=cwd, timeout=request.timeout_seconds)
		except Exception as exc:  # noqa: BLE001
			raise SubscriptionCLIError(
				SubscriptionErrorCode.RUNTIME_UNREACHABLE,
				f"transport error while running gemini turn: {exc}",
			) from exc

		if result.timed_out:
			raise SubscriptionCLIError(
				SubscriptionErrorCode.CLI_PROCESS_TIMEOUT,
				"gemini turn timed out",
			)

		if result.exit_code != 0:
			# Per error_malformed_resume.meta.md: neither JSON-shaped nor plain-text
			# error format is confirmed for Gemini specifically (unlike Claude/Codex,
			# both of which are confirmed to emit plain-text stderr even when JSON
			# output was requested). Surface stderr verbatim rather than guessing a
			# structured shape.
			#
			# H9 fix (review finding, Track-Item: fix-gemini-h3-h9): a logout/auth
			# failure must be classified as AUTH_REQUIRED and surfaced via
			# `events`, matching the pattern in claude.py's `_parse_turn_output`
			# (`_classify_stderr` -> `events=[{"source": "cli_stderr", "code": ...}]`).
			# Without this, executor.py::_extract_error_code() sees no `code` on
			# any event, never recognizes AUTH_REQUIRED, and fails the run outright
			# instead of parking it for re-authentication (plan §26.4/§62.4).
			code = self._classify_stderr(result.stderr or "")
			auth_reason = self._sanitize(result.stderr) if code is SubscriptionErrorCode.AUTH_REQUIRED else None
			return SubscriptionTurnResult(
				status="failed",
				final_text=None,
				provider_session_id=request.provider_session_id,
				exit_code=result.exit_code,
				raw_debug_ref=result.stderr[:4000] if result.stderr else None,
				auth_reason=auth_reason,
				events=[{"source": "cli_stderr", "code": code.value}],
			)

		parsed = self._parse_turn_output(result.stdout)

		return SubscriptionTurnResult(
			status="success",
			final_text=parsed.final_text,
			provider_session_id=parsed.session_id or request.provider_session_id,
			usage=parsed.usage,
			reasoning_summary=parsed.reasoning_summary,
			exit_code=result.exit_code,
		)

	# ------------------------------------------------------------------
	# Defensive JSON parsing
	# ------------------------------------------------------------------

	def _parse_turn_output(self, stdout: str) -> _ParsedTurnOutput:
		"""Best-effort, defensive parse of a Gemini `--output-format json` payload.

		THIS MUST BE TIGHTENED AFTER A REAL LIVE CAPTURE (Stage 12). Per
		`create_session.meta.md`/`resume_turn.meta.md`, no worked example of the
		actual response schema was found anywhere in the fetched Gemini CLI docs —
		this is the single highest-priority unresolved gap the Stage 0 spike flagged.
		Field names below (`result`/`response`/`text`, `session_id`/`sessionId`/
		`session`, `usage`/`tokenUsage`/`stats`) are guesses based on the shapes used
		by the sibling Claude (`session_id`/`result`/`usage`) and Codex
		(`thread_id`/`usage` in `turn.completed`) adapters, chosen only because
		Gemini's docs describe conceptually similar data (session id, usage,
		reasoning/thoughts) without giving field names. None of these guesses are
		confirmed.

		Strategy: try several plausible top-level key names for each field; if the
		payload cannot even be parsed as JSON, or none of the expected top-level keys
		are present in a dict, raise CLI_OUTPUT_PARSE_FAILED cleanly instead of
		crashing with a raw KeyError/JSONDecodeError.
		"""
		text = stdout.strip()
		if not text:
			raise SubscriptionCLIError(
				SubscriptionErrorCode.CLI_OUTPUT_PARSE_FAILED,
				"gemini --output-format json produced empty stdout",
			)

		try:
			data = json.loads(text)
		except json.JSONDecodeError as exc:
			raise SubscriptionCLIError(
				SubscriptionErrorCode.CLI_OUTPUT_PARSE_FAILED,
				f"gemini stdout was not valid JSON: {exc}",
			) from exc

		if not isinstance(data, dict):
			raise SubscriptionCLIError(
				SubscriptionErrorCode.CLI_OUTPUT_PARSE_FAILED,
				f"gemini JSON output was not a top-level object (got {type(data).__name__})",
			)

		final_text = _first_str(data, ("result", "response", "text", "output", "message"))
		session_id = _first_str(data, ("session_id", "sessionId", "session", "session_uuid"))
		# 'usage' block: try common key names, default to {} rather than failing the
		# whole parse - usage is informational (plan §58.2), never load-bearing.
		usage = _first_dict(data, ("usage", "tokenUsage", "stats", "token_usage")) or {}
		reasoning_summary = _first_str(data, ("reasoning_summary", "thoughts", "reasoning", "thought_summary"))

		if final_text is None:
			# We got parseable JSON but couldn't find anything resembling the answer
			# text under any plausible key — this is exactly the "plausible
			# malformed/unexpected-shape" case the task calls out. Raise cleanly.
			raise SubscriptionCLIError(
				SubscriptionErrorCode.CLI_OUTPUT_PARSE_FAILED,
				"gemini JSON output did not contain a recognizable result/response/text field "
				f"(top-level keys: {sorted(data.keys())!r}); schema is unconfirmed, see _parse_turn_output",
			)

		return _ParsedTurnOutput(
			final_text=final_text,
			session_id=session_id,
			usage=usage,
			reasoning_summary=reasoning_summary,
		)


def _first_str(data: dict[str, Any], keys: tuple[str, ...]) -> str | None:
	for key in keys:
		value = data.get(key)
		if isinstance(value, str) and value:
			return value
	return None


def _first_dict(data: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any] | None:
	for key in keys:
		value = data.get(key)
		if isinstance(value, dict):
			return value
	return None
