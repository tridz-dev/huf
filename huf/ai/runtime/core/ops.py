"""Desktop/headless executor op schema constants (T01-PR12, pure move from ``ai/desktop/executor.py``).

Frappe-free so the headless runner (``scripts/huf_runner/ops``) and the Executor registry share
one op vocabulary with the Desktop protocol. ``ai/desktop/executor.py`` re-exports every name.
"""

OP_CAPABILITY = {
	"ws.info": "fs.read",
	"fs.list": "fs.read",
	"fs.read": "fs.read",
	"fs.search": "fs.read",
	"fs.write": "fs.write",
	"fs.edit": "fs.write",
	"fs.mkdir": "fs.write",
	"fs.move": "fs.write",
	"fs.trash": "fs.trash",
	"exec.run": "exec",
	# Local skills (Desktop Local Capabilities, P1). ``skill.exec`` is exec-like and is
	# never granted by ``skills.read``.
	"skill.list": "skills.read",
	"skill.read": "skills.read",
	"skill.exec": "skills.exec",
	# Background processes (P2): long-lived, confined, loopback-only dev servers and watchers.
	"proc.start": "proc",
	"proc.stop": "proc",
	"proc.list": "proc",
	"proc.logs": "proc",
	# One call into a local MCP server (P3a) or the managed browser server (P3b). Both ride the
	# ``mcp`` capability; ``browser`` is an extra lease capability that gates only whether the
	# browser tools are exposed (VALID_CAPABILITIES below).
	"mcp.call": "mcp",
}
SKILL_OPS = frozenset({"skill.list", "skill.read", "skill.exec"})
PROC_OPS = frozenset({"proc.start", "proc.stop", "proc.list", "proc.logs"})
MCP_OPS = frozenset({"mcp.call"})
VALID_OPS = frozenset(OP_CAPABILITY)
# Ops with side effects: never executed a second time for the same run (N5). ``mcp.call`` is
# opaque (an MCP tool can do anything), so it is treated as mutating.
MUTATING_OPS = frozenset(
	{
		"fs.write",
		"fs.edit",
		"fs.mkdir",
		"fs.move",
		"fs.trash",
		"exec.run",
		"skill.exec",
		"proc.start",
		"proc.stop",
		"mcp.call",
	}
)
# ``browser`` is not the capability of any op: it says the desktop has the managed browser on.
VALID_CAPABILITIES = frozenset(OP_CAPABILITY.values()) | {"browser"}
# Ops whose payload carries attacker-influenceable content (file text, names, command output).
# ``proc.start`` is included because it may return the process's first output lines.
UNTRUSTED_OPS = frozenset(
	{
		"ws.info",
		"fs.list",
		"fs.read",
		"fs.search",
		"exec.run",
		"skill.list",
		"skill.read",
		"skill.exec",
		"proc.start",
		"proc.logs",
		"mcp.call",
	}
)

# --------------------------------------------------------------------------
# Headless executor op scope (T01-PR12). Every op is listed as implemented or deferred.
# --------------------------------------------------------------------------
HEADLESS_IMPLEMENTED_OPS = frozenset(
	{
		"ws.info",
		"fs.list",
		"fs.read",
		"fs.search",
		"fs.write",
		"fs.edit",
		"fs.mkdir",
		"fs.move",
		"fs.trash",
		"exec.run",
		"mcp.call",
		"browser.screenshot",
		"artifact.upload",
		"artifact.download",
	}
)
# Deferred (owner: T01 follow-up after PR12): skills sync, optional virtual display (Xvfb,
# flag ``--display``) and background processes.
HEADLESS_DEFERRED_OPS = frozenset(
	{"skill.list", "skill.read", "skill.exec", "proc.start", "proc.stop", "proc.list", "proc.logs"}
)
# Extra headless-only ops (not in the Desktop protocol) and their capabilities.
HEADLESS_EXTRA_OP_CAPABILITY = {
	"browser.screenshot": "browser",
	"artifact.upload": "artifact",
	"artifact.download": "artifact",
}
HEADLESS_MUTATING_OPS = frozenset({"artifact.upload", "artifact.download"})
