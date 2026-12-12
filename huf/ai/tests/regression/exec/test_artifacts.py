"""Code-exec artifacts: shared-dir seeding (unsafe names), write-back, workspace caps and snapshots."""

import os
import types

import pytest

from huf.ai.tools import code_execution as ce
from huf.ai.tools import execution_sandbox as sb

from ._fakes import FakeFrappe


class _File:
	def __init__(self, file_name, path):
		self.file_name, self._path = file_name, path

	def get_full_path(self):
		return self._path


@pytest.fixture
def seed(monkeypatch, tmp_path):
	"""Patch code_execution.frappe so File artifacts resolve to files under tmp_path."""
	fake = FakeFrappe()
	shared = tmp_path / "shared"
	shared.mkdir()
	src = tmp_path / "src.bin"
	src.write_bytes(b"payload")
	fake.artifacts = []
	fake.files = {}
	fake.get_all = lambda *a, **k: list(fake.artifacts)
	fake.db = types.SimpleNamespace(get_value=lambda dt, filt, field: filt.get("file_url") if fake.files.get(filt["file_url"]) else None)
	monkeypatch.setattr(ce, "frappe", fake)

	def add(file_name, url=None):
		url = url or f"/private/files/{len(fake.artifacts)}"
		fake.artifacts.append({"name": f"A{len(fake.artifacts)}", "payload_file": url, "creation": len(fake.artifacts)})
		fake.files[url] = _File(file_name, str(src))
		fake.docs[("File", url)] = fake.files[url]

	fake.add = add
	fake.shared = str(shared)
	return fake


class TestSeedSharedDir:
	def test_safe_name_is_copied(self, seed):
		seed.add("data.csv")
		assert ce._seed_shared_dir("conv", seed.shared) == 1
		assert open(os.path.join(seed.shared, "data.csv"), "rb").read() == b"payload"

	@pytest.mark.parametrize("name", ["../evil.txt", "a/b.txt", "/etc/cron.d/x", "..", ".", "sub\\..\\x/../y/z", ""])
	def test_unsafe_name_fails_closed_and_writes_nothing(self, seed, tmp_path, name):
		seed.add(name)
		with pytest.raises(ValueError, match="unsafe file name"):
			ce._seed_shared_dir("conv", seed.shared)
		assert os.listdir(seed.shared) == [] and not (tmp_path / "evil.txt").exists()

	def test_unresolvable_file_record_fails_closed(self, seed):
		seed.artifacts.append({"name": "A0", "payload_file": "/private/files/gone", "creation": 0})
		with pytest.raises(FileNotFoundError):
			ce._seed_shared_dir("conv", seed.shared)

	def test_existing_workspace_file_is_never_overwritten(self, seed):
		open(os.path.join(seed.shared, "data.csv"), "wb").write(b"live")
		seed.add("data.csv")
		assert ce._seed_shared_dir("conv", seed.shared) == 0
		assert open(os.path.join(seed.shared, "data.csv"), "rb").read() == b"live"

	def test_newest_artifact_version_wins(self, seed, tmp_path):
		seed.add("data.csv")
		newer = tmp_path / "newer.bin"
		newer.write_bytes(b"v2")
		seed.add("data.csv")
		seed.files[seed.artifacts[1]["payload_file"]]._path = str(newer)
		assert ce._seed_shared_dir("conv", seed.shared) == 2
		assert open(os.path.join(seed.shared, "data.csv"), "rb").read() == b"v2"

	def test_artifact_without_payload_skipped(self, seed):
		seed.artifacts.append({"name": "A0", "payload_file": None, "creation": 0})
		assert ce._seed_shared_dir("conv", seed.shared) == 0


class TestWriteBack:
	@pytest.fixture
	def wb(self, monkeypatch, seed):
		made = []
		monkeypatch.setattr(ce, "create_context_artifact", lambda conv, **kw: made.append((conv, kw)))
		seed.made = made
		return seed

	def _call(self):
		return types.SimpleNamespace(conversation="conv-1", agent_run="run-1")

	def test_text_file_inlined_binary_referenced(self, wb):
		open(os.path.join(wb.shared, "a.txt"), "w").write("hello")
		open(os.path.join(wb.shared, "b.bin"), "wb").write(b"\x00\x01\xff" * 10)
		assert ce._write_back_artifacts(self._call(), wb.shared, ["a.txt", "b.bin"]) == (2, None)
		by_name = {kw["filename"]: kw for _, kw in wb.made}
		assert by_name["a.txt"]["context_policy"] == "include_summary" and by_name["a.txt"]["summary"] == "hello"
		assert by_name["b.bin"]["context_policy"] == "include_reference"

	def test_large_text_is_reference_only(self):
		policy, summary, _ = ce._classify_artifact("big.txt", b"x" * (ce.ARTIFACT_TEXT_INLINE_BYTES + 1))
		assert policy == "include_reference" and "big.txt" in summary

	def test_nul_byte_text_is_binary(self):
		assert ce._classify_artifact("n.txt", b"ab\x00cd")[0] == "include_reference"

	def test_missing_file_stops_and_reports(self, wb):
		open(os.path.join(wb.shared, "ok.txt"), "w").write("x")
		written, err = ce._write_back_artifacts(self._call(), wb.shared, ["ok.txt", "gone.txt", "never.txt"])
		assert written == 1 and "FileNotFoundError" in err and wb.errors

	def test_storage_error_fails_closed(self, wb, monkeypatch):
		open(os.path.join(wb.shared, "a.txt"), "w").write("x")

		def boom(*a, **k):
			raise OSError("disk full")

		monkeypatch.setattr(ce, "create_context_artifact", boom)
		assert ce._write_back_artifacts(self._call(), wb.shared, ["a.txt"]) == (0, "OSError: disk full")


class TestWorkspacePrimitives:
	def test_snapshot_ignores_symlinks_and_subdirs(self, tmp_path):
		ws, out = tmp_path / "ws", tmp_path / "out"
		ws.mkdir(), out.mkdir()
		(ws / "a.txt").write_text("a")
		(ws / "sub").mkdir()
		(ws / "sub" / "hidden.txt").write_text("h")
		(out / "t").write_text("t")
		os.symlink(out / "t", ws / "link")
		assert list(sb.snapshot_dir(str(ws))) == ["a.txt"]

	def test_diff_reports_new_and_changed_only(self):
		before = {"a": (1, "h1"), "b": (1, "h2"), "gone": (1, "h3")}
		after = {"a": (1, "h1"), "b": (2, "h9"), "c": (1, "h4")}
		assert sb.diff_dir_snapshots(before, after) == (["c"], ["b"])
		assert sb.diff_dir_snapshots(None, None) == ([], [])

	def test_touch_without_content_change_is_not_an_artifact(self, tmp_path):
		f = tmp_path / "a.txt"
		f.write_text("same")
		before = sb.snapshot_dir(str(tmp_path))
		os.utime(f, (1, 1))
		assert sb.diff_dir_snapshots(before, sb.snapshot_dir(str(tmp_path))) == ([], [])

	def test_cap_by_bytes_and_files(self, tmp_path):
		(tmp_path / "a").write_bytes(b"x" * 100)
		with pytest.raises(sb.DirCapExceeded) as bytes_exc:
			sb.check_dir_caps(str(tmp_path), max_bytes=50)
		assert bytes_exc.value.total_bytes == 100
		for i in range(3):
			(tmp_path / f"f{i}").write_bytes(b"")
		with pytest.raises(sb.DirCapExceeded):
			sb.check_dir_caps(str(tmp_path), max_bytes=0, max_files=3)
		assert sb.check_dir_caps(str(tmp_path), max_bytes=1000, max_files=10) == (100, 4)

	def test_symlink_bytes_not_counted(self, tmp_path):
		ws, out = tmp_path / "ws", tmp_path / "out"
		ws.mkdir(), out.mkdir()
		(out / "big").write_bytes(b"y" * 5000)
		os.symlink(out / "big", ws / "l")
		assert sb.measure_dir(str(ws)) == (0, 1)
