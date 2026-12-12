"""Memory / CPU / output / disk caps hold, and process-creation primitives are unreachable."""

import os
import unittest

from .conftest import SandboxCase, default_limits, needs_posix, needs_restricted_python


@needs_restricted_python
@needs_posix
class TestResourceExhaustion(SandboxCase):
	def test_fork_bomb_primitives_unreachable(self):
		for code in (
			"import os\nos.fork()",
			"import subprocess",
			"import multiprocessing",
			"import threading",
			"import signal",
		):
			res = self.run_guarded(code)
			self.assertNotEqual(res.exit_status, "Ok", code)

	def test_memory_bomb_capped(self):
		res = self.run_guarded(
			"x = bytearray(2 * 1024 * 1024 * 1024)\nprint(len(x))", default_limits(max_memory_mb=256)
		)
		self.assertNotEqual(res.exit_status, "Ok")
		self.assertNotIn("2147483648", res.stdout)

	def test_cpu_spin_capped(self):
		res = self.run_guarded("while True:\n\tpass", default_limits(max_cpu_seconds=1, max_wall_time_s=15))
		self.assertNotEqual(res.exit_status, "Ok")
		self.assertTrue(res.limits_hit)

	def test_output_flood_capped(self):
		res = self.run_guarded(
			"for _ in range(200000):\n\tprint('A' * 100)", default_limits(max_output_bytes=4096)
		)
		self.assertLessEqual(len(res.stdout.encode()), 4096)
		self.assertLessEqual(res.output_bytes, 4096 + 1024)

	def test_disk_fill_capped_per_file(self):
		ws = self.tenant_dir()
		res = self.run_guarded(
			"with open('big.bin','wb') as f:\n\tfor _ in range(4096):\n\t\tf.write(b'0' * 1048576)",
			scratch_dir=ws,
			limits=default_limits(max_wall_time_s=30),
		)
		self.assertNotEqual(res.exit_status, "Ok")
		size = (
			os.path.getsize(os.path.join(ws, "big.bin")) if os.path.exists(os.path.join(ws, "big.bin")) else 0
		)
		self.assertLessEqual(size, self.sandbox.MAX_FILE_SIZE_BYTES)

	def test_rlimit_fsize_applied_constant_positive(self):
		self.assertGreater(self.sandbox.MAX_FILE_SIZE_BYTES, 0)

	def test_wall_clock_floor_applied_when_limit_missing(self):
		self.assertGreater(self.sandbox.DEFAULT_WALL_TIME_S, 0)


if __name__ == "__main__":
	unittest.main()
