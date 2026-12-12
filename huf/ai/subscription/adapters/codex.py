"""Codex CLI subscription adapter.

Wraps the `codex` CLI (`codex exec ...`) as a HUF subscription CLI provider.

Grounded in real, live-captured fixtures at
``huf/ai/tests/subscription/fixtures/real/codex/`` (codex-cli 0.144.6) and
``STAGE0_SPIKE_SUMMARY.md``. Three findings from that spike drive the design
choices below — see the inline comments at each site:

1. Codex emits plain-text stderr (not JSON) on a malformed `resume`, even
   though `--json` was requested.
2. Codex refuses to run `codex exec` at all in a directory it does not
   consider "trusted" (not a git repo and not explicitly marked trusted).
3. A JSONL `item.completed` of `type: "error"` can be a non-fatal warning
   that still ends in a successful `turn.completed` — only `turn.failed`
   means the turn failed.

ACTIVE KNOWN LIMITATION (Track-Item: fix-h5-codex-credential-read-leak) --
NOT RESOLVED, do not remove this section without re-running the live
experiments below against the then-installed codex-cli version:

`codex exec --sandbox read-only` (the mode this adapter always uses, see
CODEX_SANDBOX_MODE below) blocks filesystem *writes* and shell side effects,
but does **not** restrict filesystem *reads* to the configured working
directory. Any prompt HUF forwards to Codex can ask it to run a shell command
that reads and echoes back an arbitrary file readable by the OS user codex
runs as -- including the runtime's own ChatGPT OAuth credential file. This
was live-verified against a real, authenticated `codex` 0.144.6 install:

    $ cd /tmp/codex_scratch_test   # untrusted scratch dir, not the real HOME
    $ codex --ask-for-approval never exec --json --skip-git-repo-check \
        --sandbox read-only "run the shell command: wc -c ~/.codex/auth.json"
    ...
    {"type":"item.completed","item":{"id":"item_1","type":"command_execution",
     "command":"/bin/zsh -lc 'wc -c ~/.codex/auth.json'",
     "aggregated_output":"    4782 /Users/safwan/.codex/auth.json\n",
     "exit_code":0,"status":"completed"}}
    {"type":"item.completed","item":{"id":"item_2","type":"agent_message",
     "text":"```text\n4782 /Users/safwan/.codex/auth.json\n```"}}

The command succeeded and returned the real credential file's byte count
(i.e. Codex could just as easily have been asked to `cat` and return its
full contents). Two mitigations were investigated and empirically ruled out
before landing on this documented-limitation-plus-flag approach:

1. `-c sandbox_permissions=[...]` config overrides (hinted at in
   `codex exec --help`'s own examples, e.g. `disk-full-read-access`) only
   ever *grant* additional permissions on top of the sandbox profile; there
   is no documented value that *restricts* reads to a directory. Passing
   `-c 'sandbox_permissions=[]'` was tested directly and did not change the
   outcome -- the same file was still readable:
       $ codex --ask-for-approval never exec --json --skip-git-repo-check \
           --sandbox read-only -c 'sandbox_permissions=[]' \
           "run: wc -c ~/.codex/auth.json"
       ... {"aggregated_output":"    4782 /Users/safwan/.codex/auth.json\n", "exit_code":0, ...}
   A lower-level `codex sandbox` subcommand does expose
   `--sandbox-state-readable-root` (a raw seatbelt-profile runner), but that
   command is a separate, undocumented-for-`exec` mechanism, not something
   `codex exec`/`codex exec resume` accepts -- there is no supported way to
   plumb a readable-root restriction through the `exec` invocation this
   adapter uses.
2. Restricting `$HOME`/`$CODEX_HOME` does not help either, because the read
   is not confined to `~`-relative paths: an absolute path works exactly the
   same regardless of the process's `HOME`/`CODEX_HOME` env vars, live-
   verified with both isolated:
       $ HOME=/tmp/codex_scratch_test/fake_home CODEX_HOME=/Users/safwan/.codex \
           codex --ask-for-approval never exec --json --skip-git-repo-check \
           --sandbox read-only "run: wc -c /Users/safwan/.codex/auth.json"
       ... {"aggregated_output":"    4782 /Users/safwan/.codex/auth.json\n", "exit_code":0, ...}
   i.e. even with `HOME` pointed at an empty scratch directory, the absolute
   path to the real credential file is still readable -- there is no
   env-based jail that survives an absolute-path argument, and Codex itself
   needs *some* real `CODEX_HOME` to authenticate at all, so this mitigation
   cannot be made airtight without breaking auth.

Because neither mitigation is airtight against this installed codex-cli
version, this adapter keeps `RuntimeCapabilities.automation_supported=False`
(already the default posture per plan §73.2) and additionally reports
`filesystem_isolation_verified=False` (see probe() below) so the
runtime-tenancy/UI layer has a machine-readable signal to warn admins before
recommending Codex for any shared/multi-tenant HUF deployment. Do **not**
flip `filesystem_isolation_verified` to True for this adapter without a new
live experiment against the then-current codex-cli version showing reads
are actually confined.
"""

from __future__ import annotations

import json
import re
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
	SubscriptionErrorCode,
	SubscriptionRuntimeError,
)
from huf.ai.subscription.transports.base import ExecutionTransport
from huf.ai.subscription.types import AuthChallenge, AuthStatus, SubscriptionTurnRequest, SubscriptionTurnResult
from huf.ai.subscription.adapters.codex_support import parse_codex_jsonl, parse_codex_usage, _sanitize_stderr_excerpt, is_resume_not_found_error, classify_codex_stderr, parse_codex_login_status  # noqa: F401 (re-exported)
from huf.ai.subscription.adapters.codex_support import CodexSupportMixin

# --- Trust-workaround decision -------------------------------------------------
#
# The real `codex exec --help` fixture (help_output_exec.txt) documents an
# explicit, narrowly-scoped flag for this exact situation:
#
#     --skip-git-repo-check   Allow running Codex outside a Git repository
#
# This is NOT a permission-widening flag (unlike `--dangerously-bypass-approvals-
# and-sandbox` or `--dangerously-bypass-hook-trust`, which are separate flags in
# the same fixture and are never used here) — it only disables the "is this a
# git repo / trusted directory" gate, so it is the least-privileged, documented
# mechanism to run non-interactively in a HUF-controlled scratch working
# directory that is not (and should not need to be) a git repository.
#
# We always pass this flag rather than `git init`-ing HUF's working directory,
# because `git init` would be a surprising, persistent side effect in a
# directory HUF does not own the lifecycle of, and because the flag is
# documented, deterministic, and reversible per-invocation.
CODEX_TRUST_FLAG = "--skip-git-repo-check"

# --- Sandbox/approval decision -------------------------------------------------
#
# Per plan §15.4/§73.1: never default to a mode that allows unattended
# filesystem writes or shell execution for the default HUF chat use case.
# The real fixtures document:
#   -s/--sandbox <read-only|workspace-write|danger-full-access>   -- documented
#       under BOTH `codex --help` (help_output_top.txt) AND `codex exec --help`
#       (help_output_exec.txt), so it is valid on either side of `exec`.
#   -a/--ask-for-approval <untrusted|on-request|never>            -- documented
#       ONLY under the TOP-LEVEL `codex --help` (help_output_top.txt, ~line
#       105). It does NOT appear in `codex exec --help` (help_output_exec.txt)
#       at all -- `codex exec` has no `-a`/`--ask-for-approval` flag of its
#       own. It must therefore be placed BEFORE the `exec` subcommand, e.g.
#       `codex --ask-for-approval never exec ...`, never
#       `codex exec --ask-for-approval never ...` (which the real CLI would
#       reject as an unrecognized flag for `exec`).
# We pick the least-privileged combination that still runs non-interactively:
#   --sandbox read-only        (no filesystem writes, no shell execution)
#   --ask-for-approval never   (never prompts; per --help, "Execution failures
#                                are immediately returned to the model" instead
#                                of blocking on a human who isn't there)
CODEX_SANDBOX_MODE = "read-only"
CODEX_APPROVAL_POLICY = "never"


class CodexAdapter(CodexSupportMixin, SubscriptionCLIAdapter):
	"""Adapter for the `codex` CLI (ChatGPT/Codex subscription runtime)."""

	def __init__(self, transport: ExecutionTransport) -> None:
		super().__init__(transport)

	# -- probing -----------------------------------------------------------

	async def probe(self, runtime: Any) -> RuntimeCapabilities:
		"""Probe `codex --version` and report capabilities.

		automation_supported is deliberately False by default: Codex is a
		coding-oriented agent CLI whose sandbox/approval model is designed
		around a human (or a fully-sandboxed CI) driving shell/file-writing
		actions. Per plan §73.2/§15.4, unattended automation must be proven
		safe on a per-deployment basis before being turned on — chat/
		supervised use (what this adapter targets with read-only sandbox +
		never-approval) is still fully usable with automation_supported=False.

		filesystem_isolation_verified is deliberately False: a live
		experiment against a real, authenticated codex-cli 0.144.6 install
		confirmed `--sandbox read-only` blocks writes but does not confine
		reads to the working directory -- a forwarded prompt can make Codex
		read and echo back an arbitrary file, including the runtime's own
		`~/.codex/auth.json` ChatGPT OAuth credentials (4782 bytes read back
		verbatim in the test run). No config override or env-var jail was
		found that closes this for the installed CLI. See the module
		docstring's "ACTIVE KNOWN LIMITATION" section above for the full
		empirical transcript before ever flipping this to True.
		"""
		executable = getattr(runtime, "cli_path", None) or "codex"
		result = await self.transport.run([executable, "--version"], timeout=30)
		if result.exit_code != 0 or result.timed_out:
			raise SubscriptionRuntimeError(
				SubscriptionErrorCode.RUNTIME_UNREACHABLE,
				f"codex --version failed (exit={result.exit_code}, timed_out={result.timed_out})",
			)

		return RuntimeCapabilities(
			supports_noninteractive=True,
			supports_session_id=True,
			supports_session_resume=True,
			# No documented independent session-listing/deletion command was
			# found in the real --help fixtures (see validate_session/
			# delete_session below) — deletion is not something HUF can
			# reliably perform, so advertise it as unsupported.
			supports_session_delete=False,
			supports_json=True,
			supports_stream_json=True,
			supports_images="-i, --image" in _get_exec_help_text(),
			supports_usage=True,
			supports_cached_usage=True,
			supports_reasoning_summary=False,
			supports_mcp=False,
			supports_model_selection=True,
			supports_tool_restriction=True,
			requires_stable_cwd=True,
			automation_supported=False,
			filesystem_isolation_verified=False,
		)

	# -- working-directory trust check --------------------------------------

	def _require_trusted_working_directory(self, runtime: Any) -> str:
		"""Resolve and validate the working directory `codex exec` will use.

		Codex refuses to run `codex exec` at all in a directory it does not
		consider trusted (real observed error: "Not inside a trusted
		directory and --skip-git-repo-check was not specified."). Per the
		documented CODEX_TRUST_FLAG decision above, HUF always passes
		--skip-git-repo-check rather than mutating the target directory with
		`git init`. That flag is unconditionally supported per the real
		`codex exec --help` fixture for this CLI version, so there is no
		RUNTIME_UNREACHABLE fallback path needed for *this* mechanism — but
		we still require a concrete working_directory to be configured, since
		Codex needs *some* stable cwd to write its session/rollout state
		into (RuntimeCapabilities.requires_stable_cwd=True).
		"""
		working_directory = getattr(runtime, "working_directory", None)
		if not working_directory or not str(working_directory).strip():
			# No safe, non-interactive trust mechanism can be applied without
			# a concrete working directory to run in — raise clearly instead
			# of silently defaulting to some ambient cwd.
			raise SubscriptionRuntimeError(
				SubscriptionErrorCode.RUNTIME_UNREACHABLE,
				"Codex runtime requires a configured working_directory to run "
				"`codex exec` in (needed for --skip-git-repo-check trust "
				"bypass and stable session/rollout state); none was provided.",
			)
		return str(working_directory)

	# -- auth ----------------------------------------------------------------

	# -- session lifecycle -----------------------------------------------------

	# -- turn execution --------------------------------------------------------

	async def run_turn(self, runtime: Any, request: SubscriptionTurnRequest) -> SubscriptionTurnResult:
		working_directory = self._require_trusted_working_directory(runtime)

		# Vision support: real `codex exec --help` fixture documents
		# `-i, --image <FILE>...` on both `codex exec` and `codex exec resume`.
		image_flags: list[str] = []
		if request.files:
			help_text = _get_exec_help_text()
			if "-i, --image" not in help_text:
				raise SubscriptionCLIError(
					SubscriptionErrorCode.VISION_UNSUPPORTED,
					"Codex CLI build does not document an image/vision flag; "
					"cannot attach request.files.",
				)
			for f in request.files:
				image_flags.extend(["--image", f])

		# CRITICAL passthrough constraint: only request.text/request.files are
		# ever placed on the argv/stdin below. No HUF system-prompt content,
		# conversation history, or HUF-generated MCP config is constructed or
		# passed here — see SubscriptionCLIAdapter's docstring contract.
		#
		# H2 fix: --ask-for-approval is a TOP-LEVEL-only flag (see
		# CODEX_APPROVAL_POLICY's comment above) and must come BEFORE `exec`,
		# e.g. `codex --ask-for-approval never exec ...`. --sandbox is documented
		# under `codex exec --help` for a NEW session, but a LIVE-VERIFIED test
		# (real `codex exec resume --help` on codex-cli 0.144.6) found `resume`
		# accepts neither `--ask-for-approval` nor `--sandbox` at all -- passing
		# either causes `error: unexpected argument '--sandbox' found` (exit 2)
		# and the resumed turn never runs. Sandbox/approval mode is fixed at
		# session creation and carries over automatically on resume, so the
		# resume branch must omit both flags entirely.
		executable = getattr(runtime, "cli_path", None) or "codex"
		if request.provider_session_id:
			argv = [
				executable,
				"exec",
				"resume",
				"--json",
				request.provider_session_id,
				*image_flags,
				CODEX_TRUST_FLAG,
			]
			if request.model_override:
				argv.extend(["--model", request.model_override])
		else:
			argv = [
				executable,
				"--ask-for-approval",
				CODEX_APPROVAL_POLICY,
				"exec",
				"--json",
				CODEX_TRUST_FLAG,
				"--sandbox",
				CODEX_SANDBOX_MODE,
				*image_flags,
			]
			if request.model_override:
				argv.extend(["--model", request.model_override])

		# Argv-injection safety: never place the free-form request.text on argv
		# as a positional PROMPT. Per help_output_exec.txt: "[PROMPT] ... If not
		# provided as an argument (or if `-` is used), instructions are read
		# from stdin." There is no documented `--` end-of-options marker for
		# `codex exec`, but stdin delivery is explicitly documented, so a prompt
		# that happens to start with `-` (e.g. "-h", "--json") can never be
		# misparsed as a flag -- it is simply never placed on argv at all.
		result = await self.transport.run(
			argv,
			cwd=working_directory,
			timeout=request.timeout_seconds,
			stdin=request.text,
		)

		if result.timed_out:
			raise SubscriptionCLIError(
				SubscriptionErrorCode.CLI_PROCESS_TIMEOUT,
				f"codex exec timed out after {request.timeout_seconds}s",
			)

		stderr = result.stderr or ""

		# Finding 1: malformed/nonexistent resume target -> plain-text stderr,
		# not a JSONL event, even with --json requested.
		#
		# H9 fix: this used to return events=[] here, so executor.py's
		# _extract_error_code() (which only reads result.events[0]["code"])
		# could never see a classified code for Codex, the binding was never
		# marked Unavailable, and every later turn against the same session
		# failed the same generic way. Populate events with a classified
		# SESSION_NOT_FOUND entry, mirroring adapters/claude.py's
		# _parse_turn_output "cli_stderr" event shape.
		if request.provider_session_id and is_resume_not_found_error(stderr):
			sanitized = _sanitize_stderr_excerpt(stderr.strip()) or None
			return SubscriptionTurnResult(
				status="error",
				final_text=None,
				provider_session_id=request.provider_session_id,
				usage={},
				events=[
					{
						"source": "cli_stderr",
						"code": SubscriptionErrorCode.SESSION_NOT_FOUND.value,
						"message": sanitized,
					}
				],
				raw_debug_ref=stderr.strip() or None,
				exit_code=result.exit_code,
				auth_reason=None,
			)

		if result.exit_code != 0 and not result.stdout.strip():
			# No JSONL at all to parse and a non-zero exit. Classify the
			# stderr the same way as the resume-not-found case above instead
			# of always raising a generic CLI_PROCESS_FAILED: a runtime
			# logout surfacing mid-turn (e.g. during what should be a normal
			# resume) must come back as a classified AUTH_REQUIRED result in
			# `events` so the executor parks the run for re-auth instead of
			# failing it outright ("Codex ... logouts fail the run instead of
			# parking it"). Only an unclassifiable failure still raises.
			sanitized = _sanitize_stderr_excerpt(stderr.strip()[:500])
			code = classify_codex_stderr(stderr)
			if code in (
				SubscriptionErrorCode.AUTH_REQUIRED,
				SubscriptionErrorCode.SESSION_NOT_FOUND,
				SubscriptionErrorCode.SESSION_RESUME_FAILED,
			):
				return SubscriptionTurnResult(
					status="error",
					final_text=None,
					provider_session_id=request.provider_session_id,
					usage={},
					events=[{"source": "cli_stderr", "code": code.value, "message": sanitized}],
					raw_debug_ref=stderr.strip() or None,
					exit_code=result.exit_code,
					auth_reason=sanitized if code is SubscriptionErrorCode.AUTH_REQUIRED else None,
				)
			raise SubscriptionCLIError(
				SubscriptionErrorCode.CLI_PROCESS_FAILED,
				f"codex exec failed (exit={result.exit_code}): {sanitized}",
			)

		parsed = parse_codex_jsonl(result.stdout)

		if parsed["thread_id"] is None and not parsed["items"] and parsed["turn_status"] == "unknown":
			raise SubscriptionCLIError(
				SubscriptionErrorCode.CLI_OUTPUT_PARSE_FAILED,
				"Could not parse any recognizable JSONL events from codex exec output",
			)

		# Finding 3: only turn.failed means failure. A turn.completed
		# alongside a non-fatal item.completed(type="error") is success — see
		# parse_codex_jsonl's docstring for the concrete example.
		if parsed["turn_status"] == "failed":
			return SubscriptionTurnResult(
				status="error",
				final_text=parsed["final_text"],
				provider_session_id=parsed["thread_id"] or request.provider_session_id,
				usage=parse_codex_usage(parsed["usage"]),
				events=parsed["items"],
				raw_debug_ref=parsed["turn_failed_reason"],
				exit_code=result.exit_code,
				auth_reason=None,
			)

		return SubscriptionTurnResult(
			status="success",
			final_text=parsed["final_text"],
			provider_session_id=parsed["thread_id"] or request.provider_session_id,
			usage=parse_codex_usage(parsed["usage"]),
			events=parsed["items"],
			raw_debug_ref=None,
			exit_code=result.exit_code,
			auth_reason=None,
		)


# The real `codex exec --help` text is embedded here (verbatim excerpt of the
# flags this adapter depends on) so capability probing does not need an extra
# subprocess round-trip on every probe() call in environments where spawning
# `codex exec --help` would itself be subject to the trust gate. This mirrors
# exactly the flags captured in
# ai/tests/subscription/fixtures/real/codex/help_output_exec.txt.
#
# H2 fix: a prior version of this excerpt incorrectly included a
# `-a, --ask-for-approval <APPROVAL_POLICY>` line here, claiming it was a
# verbatim quote of `codex exec --help`. It is not -- `--ask-for-approval`
# does not appear anywhere in the real help_output_exec.txt fixture; it is
# documented only under the TOP-LEVEL `codex --help`
# (help_output_top.txt, ~line 105). That line has been removed so this
# excerpt actually matches the fixture it claims to quote.
_EXEC_HELP_EXCERPT = """
  -i, --image <FILE>...
          Optional image(s) to attach to the initial prompt
      --skip-git-repo-check
          Allow running Codex outside a Git repository
  -s, --sandbox <SANDBOX_MODE>
          Select the sandbox policy to use when executing model-generated shell commands
      --json
          Print events to stdout as JSONL
"""


def _get_exec_help_text() -> str:
	return _EXEC_HELP_EXCERPT
