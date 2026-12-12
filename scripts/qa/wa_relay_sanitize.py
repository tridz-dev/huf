#!/usr/bin/env python3
"""Turn real wa-relay webhook recordings into synthetic, committable test fixtures.

Usage: wa_relay_sanitize.py INBOUND_JSONL OUT_DIR

Picks the first signed record for each wanted shape and rewrites every identifying
value (phone numbers, BSUIDs, wamids, business/phone ids, profile names, text,
captions, urls, media ids/hashes, callback data) with deterministic synthetic ones.
Structure, field names, types and error codes are preserved. Never commit the raw
JSONL or spool; commit only what this script writes. Output is seeded and stable.
"""
import hashlib
import json
import sys
from pathlib import Path

PHONE_NUMBER_ID = "106540352242922"
WABA_ID = "102290129340398"
DISPLAY = "15550783881"
WA_ID = "919876543210"
BSUID = "IN.1000000000000000001"
BASE_TS = 1792000000

WANTED = {
	"video_with_caption.json": lambda v, f: any(m.get("type") == "video" for m in v.get("messages") or []),
	"flows_status_change.json": lambda v, f: f == "flows",
	"status_failed_131053_media.json": lambda v, f: any(
		s.get("status") == "failed" and any(e.get("code") == 131053 for e in s.get("errors", []))
		for s in v.get("statuses") or []
	),
}
FREE_TEXT = {"body", "caption", "message", "details", "title", "name", "filename"}


def _h(kind: str, raw) -> str:
	return hashlib.sha256(f"{kind}:{raw}".encode()).hexdigest()


def _scrub(node, key=""):
	if isinstance(node, dict):
		return {k: _scrub(v, k) for k, v in node.items()}
	if isinstance(node, list):
		return [_scrub(v, key) for v in node]
	if not isinstance(node, str):
		return node
	if key in ("wa_id", "from", "recipient_id"):
		return WA_ID
	if key in ("user_id", "from_user_id", "recipient_user_id"):
		return BSUID
	if key == "phone_number_id":
		return PHONE_NUMBER_ID
	if key == "display_phone_number":
		return DISPLAY
	if key == "id" and node.startswith("wamid."):
		return "wamid." + _h("wamid", node)[:44].upper()
	if key == "id":
		return str(int(_h("id", node)[:12], 16))[:16]
	if key in ("sha256", "biz_opaque_callback_data"):
		return _h(key, node)[:44]
	if key == "url":
		return "https://example.invalid/media/synthetic"
	if key == "timestamp" and node.isdigit():
		return str(BASE_TS)
	if key in ("flow_id",):
		return "1000000000000001"
	if key in FREE_TEXT:
		return "synthetic " + key if key != "name" else "Test Sender"
	return node


def main(src: str, out_dir: str) -> int:
	out = Path(out_dir)
	out.mkdir(parents=True, exist_ok=True)
	pending = dict(WANTED)
	for line in Path(src).read_text().splitlines():
		try:
			rec = json.loads(line)
		except ValueError:
			continue
		body = rec.get("body")
		if not rec.get("signature_ok") or not isinstance(body, dict):
			continue
		for entry in body.get("entry", []):
			for change in entry.get("changes", []):
				for name, pred in list(pending.items()):
					if pred(change.get("value") or {}, change.get("field")):
						clean = _scrub(body)
						clean["entry"][0]["id"] = WABA_ID
						clean["entry"][0].pop("time", None)
						(out / name).write_text(json.dumps(clean, indent=2) + "\n")
						pending.pop(name)
	for name in pending:
		print(f"no match for {name}", file=sys.stderr)
	return 1 if pending else 0


if __name__ == "__main__":
	sys.exit(main(sys.argv[1], sys.argv[2]))
