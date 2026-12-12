from __future__ import annotations

import os
import re
import shutil
import time

from .schema import MAX_LIST, MAX_READ_BYTES, MAX_WRITE_BYTES, OpError


def _text_limit(params, key, default, cap):
	try:
		v = int(params.get(key) or default)
	except (TypeError, ValueError):
		raise OpError("invalid_params", f"{key} must be an integer") from None
	return max(1, min(v, cap))


def ws_info(ex, params):
	return {"label": ex.ws.label, "root": ".", "executor": "headless"}


def list_dir(ex, params):
	d = ex.ws.resolve(params.get("path") or ".")
	if not d.is_dir():
		raise OpError("not_a_directory", "not a directory")
	out = []
	for entry in sorted(d.iterdir(), key=lambda e: e.name)[:MAX_LIST]:
		out.append(
			{"name": entry.name, "type": "dir" if entry.is_dir() else "file", "size": entry.lstat().st_size}
		)
	return {"path": ex.ws.rel(d), "entries": out}


def read(ex, params):
	f = ex.ws.resolve(params.get("path"))
	if not f.is_file():
		raise OpError("not_a_file", "not a file")
	limit = _text_limit(params, "max_bytes", MAX_READ_BYTES, MAX_READ_BYTES)
	with open(f, "rb") as fh:
		data = fh.read(limit + 1)
	return {
		"path": ex.ws.rel(f),
		"content": data[:limit].decode("utf-8", "replace"),
		"truncated": len(data) > limit,
	}


def search(ex, params):
	pattern = params.get("pattern")
	if not isinstance(pattern, str) or not pattern or len(pattern) > 256:
		raise OpError("invalid_params", "pattern required (<=256 chars)")
	try:
		rx = re.compile(re.escape(pattern) if params.get("literal", True) else pattern)
	except re.error as exc:
		raise OpError("invalid_params", f"bad pattern: {exc}") from None
	base = ex.ws.resolve(params.get("path") or ".")
	hits = []
	for dirpath, _dirs, files in os.walk(base, followlinks=False):
		for name in sorted(files):
			p = ex.ws.resolve(os.path.relpath(os.path.join(dirpath, name), ex.ws.root), must_exist=False)
			if p == ex.ws.root or ex.ws.root not in p.parents or not p.is_file():
				continue
			try:
				with open(p, encoding="utf-8", errors="strict") as fh:
					for i, line in enumerate(fh, 1):
						if rx.search(line):
							hits.append({"path": ex.ws.rel(p), "line": i, "text": line.rstrip()[:300]})
							if len(hits) >= 200:
								return {"matches": hits, "truncated": True}
			except (UnicodeDecodeError, OSError):
				continue
	return {"matches": hits, "truncated": False}


def _content(params):
	c = params.get("content")
	if not isinstance(c, str):
		raise OpError("invalid_params", "content must be a string")
	if len(c.encode()) > MAX_WRITE_BYTES:
		raise OpError("too_large", f"content exceeds {MAX_WRITE_BYTES} bytes")
	return c


def write(ex, params):
	c = _content(params)
	f = ex.ws.resolve(params.get("path"), must_exist=False)
	if f.is_dir():
		raise OpError("is_a_directory", "path is a directory")
	f.parent.mkdir(parents=True, exist_ok=True)
	ex.ws.resolve(ex.ws.rel(f.parent), must_exist=True)
	f.write_text(c, encoding="utf-8")
	return {"path": ex.ws.rel(f), "bytes": len(c.encode())}


def edit(ex, params):
	f = ex.ws.resolve(params.get("path"))
	old, new = params.get("old"), params.get("new")
	if not isinstance(old, str) or not old or not isinstance(new, str):
		raise OpError("invalid_params", "old (non-empty) and new strings required")
	text = f.read_text(encoding="utf-8")
	if text.count(old) != 1:
		raise OpError("no_unique_match", f"old text must match exactly once (found {text.count(old)})")
	text = text.replace(old, new)
	if len(text.encode()) > MAX_WRITE_BYTES:
		raise OpError("too_large", "result exceeds size limit")
	f.write_text(text, encoding="utf-8")
	return {"path": ex.ws.rel(f)}


def mkdir(ex, params):
	d = ex.ws.resolve(params.get("path"), must_exist=False)
	d.mkdir(parents=True, exist_ok=True)
	return {"path": ex.ws.rel(d)}


def move(ex, params):
	src = ex.ws.resolve(params.get("src"))
	dst = ex.ws.resolve(params.get("dst"), must_exist=False)
	if src == ex.ws.root:
		raise OpError("invalid_path", "cannot move the workspace root")
	if dst.exists():
		raise OpError("exists", "destination exists")
	dst.parent.mkdir(parents=True, exist_ok=True)
	shutil.move(str(src), str(dst))
	return {"src": params["src"], "dst": ex.ws.rel(dst)}


def trash(ex, params):
	"""Move into ``.huf-trash`` inside the workspace (recoverable), never delete outright."""
	p = ex.ws.resolve(params.get("path"))
	if p == ex.ws.root:
		raise OpError("invalid_path", "cannot trash the workspace root")
	tdir = ex.ws.root / ".huf-trash"
	tdir.mkdir(exist_ok=True)
	dst = tdir / f"{int(time.time() * 1000)}-{p.name}"
	shutil.move(str(p), str(dst))
	return {"trashed": ex.ws.rel(dst)}
