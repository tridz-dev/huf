# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Safe zip extraction shared by skill archives and integration packages (split out of importer)."""

import os
import zipfile

from frappe import _

MAX_ARCHIVE_FILES = 500
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024


def safe_extract_zip(
	file_path: str,
	target_dir: str,
	*,
	max_files: int = MAX_ARCHIVE_FILES,
	max_total_bytes: int = MAX_ARCHIVE_BYTES,
) -> None:
	"""Extract a zip with zip-slip, symlink, file-count and uncompressed-size checks.

	Shared by ``.huf`` skill archives and ``.hufpkg`` integration packages. Raises
	``SkillImportError`` before writing anything when any member is unsafe.
	"""
	from huf.ai.skills.importer import SkillImportError

	try:
		with zipfile.ZipFile(file_path, "r") as zf:
			infos = zf.infolist()
			if len(infos) > max_files:
				raise SkillImportError(_("The archive has too many files."))
			if sum(i.file_size for i in infos) > max_total_bytes:
				raise SkillImportError(_("The archive is larger than the allowed size."))
			root = os.path.realpath(target_dir)
			for info in infos:
				name = info.filename.replace("\\", "/")
				if name.startswith("/") or ".." in name.split("/") or (len(name) > 1 and name[1] == ":"):
					raise SkillImportError(_("The archive contains an unsafe path."))
				if (info.external_attr >> 16) & 0o170000 == 0o120000:
					raise SkillImportError(_("The archive contains a symbolic link."))
				dest = os.path.realpath(os.path.join(root, name))
				if dest != root and not dest.startswith(root + os.sep):
					raise SkillImportError(_("The archive contains an unsafe path."))
			zf.extractall(target_dir)
	except zipfile.BadZipFile as e:
		raise SkillImportError(_("The uploaded file is not a valid archive.")) from e
