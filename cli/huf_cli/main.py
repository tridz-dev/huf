"""The ``huf`` command."""

from __future__ import annotations

import argparse
import os
import signal
import sys
import time

from huf_cli import __version__, at_login, claude, credentials, local_state
from huf_cli.api import ApiError, Client, NetworkError, normalize_site, quote
from huf_cli.connector import Connector, ConnectorStopped
from huf_cli.login import LoginFailed, SignInNeeded, device_login
from huf_cli.retry import is_transient
from huf_cli.terminal import clean, clean_line

RUN_POLL_SECONDS = 2
TERMINAL_STATUSES = ("completed", "failed", "cancelled")
EXIT_ERROR = 1
EXIT_NEEDS_ATTENTION = 3  # starting the connector again cannot help until the user has done something


class UsageError(Exception):
	pass


def _pick_site(args) -> str:
	if args.site or os.environ.get("HUF_SITE"):
		return normalize_site(args.site or os.environ["HUF_SITE"])
	sites = list(credentials.load_all())
	if len(sites) == 1:
		return sites[0]
	raise UsageError("Choose a site with --site URL." + (f" Signed in to: {', '.join(sites)}" if sites else ""))


def _signed_in_client(args) -> Client:
	site = _pick_site(args)
	credential = credentials.load_all().get(site)
	if not credential:
		raise UsageError(f"Not signed in to {site}. Run `huf login --site {site}` first.")
	return Client(site, credential["api_key"])


def cmd_login(args) -> int:
	device_login(_pick_site(args))
	return 0


def _connector_error(exc: Exception, site: str) -> str:
	"""Say in plain words why the connector ended."""
	if isinstance(exc, ApiError) and exc.status == 401:
		return f"{site} no longer accepts this sign-in. Run `huf login --site {site}`, then `huf connect claude`."
	if isinstance(exc, ApiError) and not is_transient(exc):
		return f"{site} refused the connector: {exc}"
	return str(exc)


def cmd_connect(args) -> int:
	site = _pick_site(args)
	if args.at_login is not None:
		return _set_at_login(site, args.parallel) if args.at_login else _unset_at_login(site)
	if args.started_at_login:
		at_login.trim_log(site)
	state = local_state.LocalState(site)
	state.start()

	def interrupt(*_args):
		raise KeyboardInterrupt

	signal.signal(signal.SIGTERM, interrupt)
	try:
		_serve(site, args.parallel, state, may_sign_in=not args.started_at_login)
	except ConnectorStopped as exc:
		state.stopped(str(exc))
		print(exc)
	except KeyboardInterrupt:
		state.stopped("Stopped on this computer.")
		print("Connector stopped.")
	except (ApiError, NetworkError, LoginFailed, SignInNeeded, claude.ClaudeUnavailable) as exc:
		message = _connector_error(exc, site)
		signed_out = isinstance(exc, (LoginFailed, SignInNeeded, claude.ClaudeSignedOut)) or getattr(exc, "status", 0) == 401
		state.stopped(message, needs_sign_in=signed_out)
		print(f"huf: {message}", file=sys.stderr)
		if is_transient(exc) or isinstance(exc, LoginFailed):
			return EXIT_ERROR
		# macOS starts a login item again after every failure, which cannot help here.
		return 0 if args.started_at_login else EXIT_NEEDS_ATTENTION
	finally:
		state.close()
	return 0


def _set_at_login(site: str, parallel: int) -> int:
	at_login.require_supported()
	executable = claude.find_claude()
	claude.require_subscription(executable)
	if site not in credentials.load_all():
		device_login(site)
	at_login.turn_on(site, executable, parallel)
	print(f"The connector for {site} is starting, and will start each time you log in to this Mac.")
	print(f"See `huf status`. Its log is {at_login.log_path(site)}.")
	print("Turn this off with `huf disconnect --at-login`.")
	return 0


def _unset_at_login(site: str) -> int:
	was_on = at_login.turn_off(site)
	print(f"The connector for {site} " + ("no longer starts" if was_on else "was not set to start") + " at login.")
	return 0


def _serve(site: str, parallel: int, state: local_state.LocalState, may_sign_in: bool = True) -> None:
	executable = claude.find_claude()
	status = claude.require_subscription(executable)
	print(f"Claude is signed in with a subscription ({status.get('subscriptionType') or 'Claude account'}).")
	credential = credentials.load_all().get(site)
	if not credential:
		if not may_sign_in:  # nobody would see the code
			raise SignInNeeded(f"Not signed in to {site}. Run `huf connect claude --at-login` again.")

		def on_retry(error, delay):
			print(f"{str(error).rstrip('.')}. Trying again in {delay:.0f} s.")
			state.retrying(str(error), delay)

		credential = device_login(site, on_retry=on_retry)
	Connector(Client(site, credential["api_key"]), executable, parallel=parallel, state=state).run()


def _run_turn(client: Client, agent: str, text: str, conversation: str | None, timeout: float) -> int:
	body = {"agent_id": agent, "input": text}
	if conversation:
		body["conversation_id"] = conversation
	started = client.post("/responses", body, timeout=timeout)  # some agents answer directly
	print(f"Conversation: {clean_line(started['conversation_id'])}", file=sys.stderr)
	run = {"status": started["status"], "output": started.get("output")}
	deadline = time.monotonic() + timeout
	while run["status"] not in TERMINAL_STATUSES:
		if time.monotonic() >= deadline:
			print(f"Still running after {timeout:.0f} s. Run: {clean_line(started['response_id'])}", file=sys.stderr)
			return 1
		time.sleep(RUN_POLL_SECONDS)
		try:
			run = client.get(f"/runs/{quote(started['response_id'])}")
		except ApiError as exc:
			if exc.status != 429:
				raise
			time.sleep(exc.retry_after or 5)
	if run["status"] == "completed":
		print(clean(run.get("output") or ""))
		return 0
	print(clean(run.get("output") or f"The run {run['status']}."), file=sys.stderr)
	return 1


def cmd_run(args) -> int:
	return _run_turn(_signed_in_client(args), args.agent, args.message, None, args.timeout)


def cmd_message(args) -> int:
	client = _signed_in_client(args)
	conversation = client.get(f"/conversations/{quote(args.conversation)}")
	return _run_turn(client, conversation["agent_id"], args.text, args.conversation, args.timeout)


def _claude_line() -> str:
	"""Claude's sign-in as the connector sees it: without any API key from the shell."""
	try:
		status = claude.auth_status(claude.find_claude())
	except claude.ClaudeUnavailable as exc:
		return str(exc)
	try:
		claude.check_subscription(status)
		text = f"signed in with a subscription ({status.get('subscriptionType') or 'Claude account'})"
	except claude.ClaudeUnavailable as exc:
		text = str(exc).rstrip(".")
	return f"{text}, sign-in method: {status.get('authMethod') or 'none'}"


def _site_line(site: str, credential: dict | None) -> str:
	"""The connector as the site sees it; it may be on another computer."""
	if not credential:
		return "not signed in"
	try:
		brain = Client(site, credential["api_key"]).get("/brains")
	except (ApiError, NetworkError) as exc:
		return str(exc)
	if not brain["online"]:
		return "no connector online"
	version = brain.get("connector_version")
	return clean_line(f"connector online on {brain.get('label') or 'a computer'}" + (f", version {version}" if version else ""))


def cmd_status(args) -> int:
	print(f"huf {__version__}")
	print(f"Claude: {_claude_line()}")
	saved = credentials.load_all()
	sites = [normalize_site(args.site)] if args.site else sorted({*saved, *local_state.running_sites(), *at_login.sites()})
	if not sites:
		print("Huf: not signed in")
	for site in sites:
		credential = saved.get(site)
		print(site + (f" ({clean_line(credential.get('user'))})" if credential else ""))
		print(f"  This computer: {local_state.describe(site)}")
		print(f"  Start at login: {at_login.describe(site)}")
		print(f"  Site: {_site_line(site, credential)}")
	return 0


def cmd_disconnect(args) -> int:
	site = _pick_site(args)
	if args.at_login:
		_unset_at_login(site)
		if site not in credentials.load_all():
			return 0
	elif args.forget and at_login.is_on(site):
		_unset_at_login(site)  # it cannot work without the sign-in
	client = _signed_in_client(args)
	try:
		stopped = client.post("/brains/disconnect")["disconnected"]
		print("Connector stopped." if stopped else "No connector was online.")
		if at_login.is_on(site):
			print("It starts again at your next login. To turn that off, run `huf disconnect --at-login`.")
	finally:
		if args.forget and credentials.forget(client.site):
			print(f"Forgot the sign-in for {client.site}. Revoke its API key on the site to end it for good.")
	return 0


def build_parser() -> argparse.ArgumentParser:
	parser = argparse.ArgumentParser(prog="huf", description="Run Huf agents on your own Claude login.")
	parser.add_argument("--version", action="version", version=__version__)
	common = argparse.ArgumentParser(add_help=False)
	common.add_argument("--site", help="site address (default: HUF_SITE, or the only site you are signed in to)")
	turn = argparse.ArgumentParser(add_help=False)
	turn.add_argument("--timeout", type=float, default=600, help="seconds to wait for the answer")
	commands = parser.add_subparsers(dest="command", required=True)

	login = commands.add_parser("login", parents=[common], help="sign in to a Huf site")
	login.set_defaults(handler=cmd_login)

	connect = commands.add_parser("connect", parents=[common], help="answer your agent turns on this computer")
	connect.add_argument("brain", choices=["claude"])
	connect.add_argument("--parallel", type=int, choices=range(1, 5), default=2, help="turns to run at once")
	start = connect.add_mutually_exclusive_group()
	start.add_argument(
		"--at-login", action="store_true", default=None, help="macOS: start now and each time you log in"
	)
	start.add_argument(
		"--no-at-login", action="store_false", dest="at_login", help="macOS: no longer start when you log in"
	)
	start.add_argument("--started-at-login", action="store_true", help=argparse.SUPPRESS)
	connect.set_defaults(handler=cmd_connect)

	run = commands.add_parser("run", parents=[common, turn], help="start a conversation with an agent")
	run.add_argument("agent")
	run.add_argument("--message", "-m", required=True)
	run.set_defaults(handler=cmd_run)

	message = commands.add_parser("message", parents=[common, turn], help="continue a conversation")
	message.add_argument("conversation")
	message.add_argument("text")
	message.set_defaults(handler=cmd_message)

	status = commands.add_parser("status", parents=[common], help="show sign-ins and the connector")
	status.set_defaults(handler=cmd_status)

	disconnect = commands.add_parser("disconnect", parents=[common], help="stop your connector")
	disconnect.add_argument("--forget", action="store_true", help="also delete the saved Huf sign-in")
	disconnect.add_argument("--at-login", action="store_true", help="macOS: also no longer start when you log in")
	disconnect.set_defaults(handler=cmd_disconnect)
	return parser


def main(argv: list[str] | None = None) -> int:
	args = build_parser().parse_args(argv)
	if hasattr(sys.stdout, "reconfigure"):
		sys.stdout.reconfigure(line_buffering=True)  # show the sign-in code at once in a pipe or log file too
	try:
		return args.handler(args)
	except (
		UsageError, ValueError, LoginFailed, ApiError, NetworkError, claude.ClaudeUnavailable, at_login.AtLoginError,
	) as exc:  # fmt: skip
		print(f"huf: {exc}", file=sys.stderr)
		return EXIT_ERROR
	except KeyboardInterrupt:
		return 130
