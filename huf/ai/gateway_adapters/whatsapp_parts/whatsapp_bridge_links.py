# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Media-link MIME/extension rules split out of ``whatsapp_bridge``."""

from __future__ import annotations

from huf.ai.gateway_adapters import whatsapp_messages as wm

_LINK_EXTENSIONS = {
	"image": (".jpg", ".jpeg", ".png"),
	"video": (".mp4", ".3gp", ".3gpp"),
	"audio": (".aac", ".amr", ".mp3", ".m4a", ".mp4", ".ogg", ".oga", ".opus"),
	"document": (".pdf", ".txt", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"),
	"sticker": (".webp",),
}
_LINK_MIME_PREFIX = {"image": "image/", "video": "video/", "audio": "audio/", "sticker": "image/"}
_GENERIC_MIMES = ("", "application/octet-stream")  # same value the original module-level lookup resolved to


def _link_mime_ok(kind: str, mime: str, path: str) -> bool:
	if mime in ("text/html", "application/xhtml+xml"):
		return False
	if mime in _GENERIC_MIMES:
		return path.lower().endswith(_LINK_EXTENSIONS[kind])
	if kind in _LINK_MIME_PREFIX:
		return mime.startswith(_LINK_MIME_PREFIX[kind]) and (kind != "sticker" or mime == "image/webp")
	return mime in wm.MEDIA_RULES["document"][1] or (mime.startswith("application/") and not mime.endswith(("+xml", "javascript")))
