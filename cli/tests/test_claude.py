import json
import os
from pathlib import Path

import pytest
from conftest import SUBSCRIPTION, wait_until
from huf_cli import claude

SITE = "https://huf.example.com"


def _alive(pid):
	try:
		os.kill(pid, 0)
	except ProcessLookupError:
		return False
	# In a container whose first process does not clean up, a killed process stays listed as a zombie.
	stat = Path(f"/proc/{pid}/stat")
	return not (stat.exists() and stat.read_text().rpartition(")")[2].split()[0] == "Z")


def test_turn_returns_the_answer_and_usage(fake_claude, turn):
	result = claude.run_turn(fake_claude.path, SITE, {**turn, "knowledge": ""})
	assert result == {
		"status": "success",
		"text": "echo: secret prompt text",
		"usage": {"input_tokens": 3, "output_tokens": 5},
	}


def test_argv_holds_no_prompt_instructions_knowledge_or_token(fake_claude, turn):
	claude.run_turn(fake_claude.path, SITE, turn)
	call = fake_claude.calls[0]
	assert "secret" not in " ".join(call["argv"])
	assert "secret" not in json.dumps(call["env"])
	assert call["system"] == turn["instructions"]
	assert turn["knowledge"] in call["prompt"] and call["prompt"].endswith(turn["prompt"])


def test_argv_flags(fake_claude, turn):
	claude.run_turn(fake_claude.path, SITE, turn)
	argv = fake_claude.calls[0]["argv"]
	assert argv[:6] == ["-p", "--output-format", "json", "--restricted", "--tools", ""]
	assert "--disable-slash-commands" in argv
	assert "--strict-mcp-config" in argv and "--safe-mode" in argv and "--mcp-config" not in argv
	assert argv[argv.index("--system-prompt-snapshot") + 1] == "off"
	assert argv[argv.index("--session-id") + 1] == turn["session_id"]
	assert argv[argv.index("--model") + 1] == "haiku"
	assert "--resume" not in argv


@pytest.mark.parametrize("text", ["/config theme=light", " \n/usage", "\ufeff/usage"])
def test_a_prompt_cannot_be_read_as_a_command(fake_claude, turn, text):
	claude.run_turn(fake_claude.path, SITE, {**turn, "prompt": text, "knowledge": ""})
	claude.run_turn(fake_claude.path, SITE, {**turn, "prompt": text})
	claude.run_turn(fake_claude.path, SITE, {**turn, "prompt": "what is /etc?", "knowledge": ""})
	alone, with_knowledge, ordinary = [call["prompt"] for call in fake_claude.calls]
	assert alone == f"Message:\n\n{text}"
	assert with_knowledge.startswith("Reference material")
	assert ordinary == "what is /etc?"


def test_mentions_attach_no_files_and_stay_in_the_text(fake_claude, turn, monkeypatch):
	monkeypatch.setenv("CLAUDE_CODE_DISABLE_ATTACHMENTS", "0")
	text = "mail bob@example.com about @notes.txt"
	claude.run_turn(fake_claude.path, SITE, {**turn, "prompt": text, "knowledge": "see @facts.txt"})
	call = fake_claude.calls[0]
	assert call["env"]["CLAUDE_CODE_DISABLE_ATTACHMENTS"] == "1"
	assert call["prompt"].endswith(text) and "see @facts.txt" in call["prompt"]


def test_instruction_file_is_private_and_removed(fake_claude, turn):
	claude.run_turn(fake_claude.path, SITE, turn)
	call = fake_claude.calls[0]
	assert call["system_mode"] == "0o600"
	assert Path(call["cwd"]).stat().st_mode & 0o777 == 0o700
	assert not list(Path(call["cwd"]).glob(".instructions-*"))


def test_no_system_prompt_flag_without_instructions(fake_claude, turn):
	claude.run_turn(fake_claude.path, SITE, {**turn, "instructions": ""})
	assert "--append-system-prompt-file" not in fake_claude.calls[0]["argv"]


def test_api_keys_and_provider_switches_never_reach_the_child(fake_claude, turn, monkeypatch):
	blocked = [
		"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK",
		"CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_SESSION_ID", "AWS_SECRET_ACCESS_KEY",
	]  # fmt: skip
	for name in blocked:
		monkeypatch.setenv(name, "x")
	monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/somewhere")
	claude.run_turn(fake_claude.path, SITE, turn)
	env = fake_claude.calls[0]["env"]
	assert not set(blocked) & set(env)
	assert env["CLAUDE_CONFIG_DIR"] == "/somewhere" and env["PATH"]


@pytest.mark.parametrize(
	"status",
	[
		{"loggedIn": True, "authMethod": "api_key", "apiKeySource": "ANTHROPIC_API_KEY"},
		{**SUBSCRIPTION, "apiKeySource": "apiKeyHelper"},
		{"loggedIn": False},
	],
)
def test_without_a_subscription_login_claude_is_not_run(fake_claude, turn, status):
	fake_claude.sign_in(status)
	result = claude.run_turn(fake_claude.path, SITE, turn)
	assert result["error_code"] == claude.AUTH_REQUIRED
	assert fake_claude.calls == []


def test_resume_uses_the_same_folder(fake_claude, turn):
	claude.run_turn(fake_claude.path, SITE, turn)
	result = claude.run_turn(fake_claude.path, SITE, {**turn, "resume": True})
	first, second = fake_claude.calls
	assert result["status"] == "success"
	assert first["cwd"] == second["cwd"]
	assert second["argv"][second["argv"].index("--resume") + 1] == turn["session_id"]
	assert "--session-id" not in second["argv"]


def test_resume_of_an_unknown_session_is_reported(fake_claude, turn):
	result = claude.run_turn(fake_claude.path, SITE, {**turn, "resume": True})
	assert result["error_code"] == claude.SESSION_NOT_FOUND


def test_timeout_kills_the_whole_process_group(fake_claude, turn, home):
	result = claude.run_turn(fake_claude.path, SITE, {**turn, "prompt": "HANG", "timeout_seconds": 2})
	assert result["error_code"] == claude.PROCESS_TIMEOUT
	child = int((home / "child.pid").read_text())
	assert wait_until(lambda: not _alive(child), 5)


def test_stop_request_kills_the_process(fake_claude, turn, home):
	result = claude.run_turn(
		fake_claude.path, SITE, {**turn, "prompt": "HANG"}, should_stop=(home / "child.pid").exists
	)
	assert result["status"] == "error"
	child = int((home / "child.pid").read_text())
	assert wait_until(lambda: not _alive(child), 5)


@pytest.mark.parametrize("change", [{"model": "--dangerously-skip-permissions"}, {"session_id": "--continue"}])
def test_values_from_the_site_cannot_become_flags(fake_claude, turn, change):
	result = claude.run_turn(fake_claude.path, SITE, {**turn, **change})
	assert result["error_code"] == claude.PROCESS_FAILED
	assert fake_claude.calls == []


@pytest.mark.parametrize(
	"change",
	[
		*({"timeout_seconds": value} for value in (None, "5", True, 0, -1, float("nan"), float("inf"))),
		*({"prompt": value} for value in (None, "", " ", 5, ["x"], "x" * (claude.MAX_INPUT_CHARS + 1))),
		{"knowledge": ["x"]},
		{"instructions": "x" * claude.MAX_INPUT_CHARS},
	],
	ids=lambda change: str(change)[:40],
)
def test_unusable_values_are_refused_before_claude_starts(fake_claude, turn, change):
	result = claude.run_turn(fake_claude.path, SITE, {**turn, **change})
	assert result["error_code"] == claude.PROCESS_FAILED
	assert fake_claude.calls == []


def test_a_turn_without_a_timeout_is_refused(fake_claude, turn):
	del turn["timeout_seconds"]
	assert claude.run_turn(fake_claude.path, SITE, turn)["error_code"] == claude.PROCESS_FAILED
	assert fake_claude.calls == []


def test_a_long_timeout_is_capped(fake_claude, turn, monkeypatch):
	monkeypatch.setattr(claude, "MAX_TIMEOUT_SECONDS", 1)
	result = claude.run_turn(fake_claude.path, SITE, {**turn, "prompt": "HANG", "timeout_seconds": 10**9})
	assert result["error_code"] == claude.PROCESS_TIMEOUT


def test_an_unexpected_error_does_not_leave_claude_running(fake_claude, turn, home):
	def should_stop():
		if (home / "child.pid").exists():
			raise RuntimeError
		return False

	with pytest.raises(RuntimeError):
		claude.run_turn(fake_claude.path, SITE, {**turn, "prompt": "HANG"}, should_stop)
	child = int((home / "child.pid").read_text())
	assert wait_until(lambda: not _alive(child), 5)


@pytest.mark.parametrize("name", ["../../etc", "..", "a/b", ".hidden", ""])
def test_conversation_folder_stays_inside_its_root(home, name):
	root = home / ".local" / "share" / "huf" / "brains" / "huf.example.com"
	assert claude.conversation_dir(SITE, name).resolve().parent == root.resolve()


def test_conversation_folders_do_not_collide(home):
	assert claude.conversation_dir(SITE, "a/b") != claude.conversation_dir(SITE, "a-b")


def test_error_output_hides_the_home_folder(home):
	assert str(home) not in claude.parse_output("", f"cannot read {home}/x")["error"]
	assert claude.parse_output("", "")["error_code"] == claude.PARSE_FAILED
	assert claude.parse_output('{"is_error": true, "result": "bad model"}', "")["error"] == "bad model"
