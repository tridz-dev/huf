"""The ``huf`` command."""

from __future__ import annotations

import argparse
import os
import signal
import sys
import time

from huf_cli import __version__, claude, credentials
from huf_cli.api import ApiError, Client, NetworkError, normalize_site, quote
from huf_cli.connector import Connector, ConnectorStopped
from huf_cli.login import LoginFailed, device_login

RUN_POLL_SECONDS = 2
TERMINAL_STATUSES = ("completed", "failed", "cancelled")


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
		raise UsageError(f"Not signed in to {site}. Run `huf connect claude --site {site}` first.")
	return Client(site, credential["api_key"])


def cmd_connect(args) -> int:
	executable = claude.find_claude()
	status = claude.require_subscription(executable)
	print(f"Claude is signed in with a subscription ({status.get('subscriptionType') or 'Claude account'}).")
	site = _pick_site(args)
	credential = credentials.load_all().get(site) or device_login(site)

	def interrupt(*_args):
		raise KeyboardInterrupt

	signal.signal(signal.SIGTERM, interrupt)
	try:
		Connector(Client(site, credential["api_key"]), executable, parallel=args.parallel).run()
	except ConnectorStopped as exc:
		print(exc)
	except KeyboardInterrupt:
		print("Connector stopped.")
	return 0


def _run_turn(client: Client, agent: str, text: str, conversation: str | None, timeout: float) -> int:
	body = {"agent_id": agent, "input": text}
	if conversation:
		body["conversation_id"] = conversation
	started = client.post("/responses", body, timeout=timeout)  # some agents answer directly
	print(f"Conversation: {started['conversation_id']}", file=sys.stderr)
	run = {"status": started["status"], "output": started.get("output")}
	deadline = time.monotonic() + timeout
	while run["status"] not in TERMINAL_STATUSES:
		if time.monotonic() >= deadline:
			print(f"Still running after {timeout:.0f} s. Run: {started['response_id']}", file=sys.stderr)
			return 1
		time.sleep(RUN_POLL_SECONDS)
		try:
			run = client.get(f"/runs/{quote(started['response_id'])}")
		except ApiError as exc:
			if exc.status != 429:
				raise
			time.sleep(exc.retry_after or 5)
	if run["status"] == "completed":
		print(run.get("output") or "")
		return 0
	print(run.get("output") or f"The run {run['status']}.", file=sys.stderr)
	return 1


def cmd_run(args) -> int:
	return _run_turn(_signed_in_client(args), args.agent, args.message, None, args.timeout)


def cmd_message(args) -> int:
	client = _signed_in_client(args)
	conversation = client.get(f"/conversations/{quote(args.conversation)}")
	return _run_turn(client, conversation["agent_id"], args.text, args.conversation, args.timeout)


def cmd_status(args) -> int:
	try:
		status = claude.require_subscription(claude.find_claude())
		print(f"Claude: signed in with a subscription ({status.get('subscriptionType') or 'Claude account'})")
	except claude.ClaudeUnavailable as exc:
		print(f"Claude: {exc}")
	sites = credentials.load_all()
	if args.site:
		site = normalize_site(args.site)
		sites = {site: sites[site]} if site in sites else {}
	if not sites:
		print("Huf: not signed in")
	for site, credential in sites.items():
		try:
			brain = Client(site, credential["api_key"]).get("/brains")
			state = f"connector online on {brain.get('label') or 'a computer'}" if brain["online"] else "no connector online"
		except (ApiError, NetworkError) as exc:
			state = str(exc)
		print(f"{site}: {credential.get('user')}, {state}")
	return 0


def cmd_disconnect(args) -> int:
	client = _signed_in_client(args)
	try:
		stopped = client.post("/brains/disconnect")["disconnected"]
		print("Connector stopped." if stopped else "No connector was online.")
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

	connect = commands.add_parser("connect", parents=[common], help="answer your agent turns on this computer")
	connect.add_argument("brain", choices=["claude"])
	connect.add_argument("--parallel", type=int, choices=range(1, 5), default=2, help="turns to run at once")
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
	disconnect.set_defaults(handler=cmd_disconnect)
	return parser


def main(argv: list[str] | None = None) -> int:
	args = build_parser().parse_args(argv)
	try:
		return args.handler(args)
	except (UsageError, ValueError, LoginFailed, ApiError, NetworkError, claude.ClaudeUnavailable) as exc:
		print(f"huf: {exc}", file=sys.stderr)
		return 1
	except KeyboardInterrupt:
		return 130
