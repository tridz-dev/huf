"""_strip_group_other_write: chmod go-w on the private NLTK copy only."""

import os
import stat
import tempfile
import unittest

from huf.ai.knowledge import nltk_env


def _mode(path):
	return stat.S_IMODE(os.lstat(path).st_mode)


class TestStripGroupOtherWrite(unittest.TestCase):
	def setUp(self):
		self.tmp = tempfile.TemporaryDirectory()
		self.root = os.path.join(self.tmp.name, "nltk_data")
		os.makedirs(os.path.join(self.root, "corpora", "stopwords"))
		self.file = os.path.join(self.root, "corpora", "stopwords", "english")
		with open(self.file, "w") as f:
			f.write("the\n")
		self.outside = os.path.join(self.tmp.name, "outside")
		with open(self.outside, "w") as f:
			f.write("x")
		os.chmod(self.outside, 0o666)  # noqa: S103 - fixture must be world-writable
		os.symlink(self.outside, os.path.join(self.root, "corpora", "link"))
		for d in (self.root, os.path.join(self.root, "corpora"), os.path.dirname(self.file)):
			os.chmod(d, 0o777)  # noqa: S103 - fixture must be world-writable
		os.chmod(self.file, 0o664)

	def tearDown(self):
		self.tmp.cleanup()

	def test_strips_write_keeps_owner_bits(self):
		nltk_env._strip_group_other_write(self.root)
		self.assertEqual(_mode(self.file), 0o644)
		for d in (self.root, os.path.join(self.root, "corpora"), os.path.dirname(self.file)):
			self.assertEqual(_mode(d), 0o755)

	def test_does_not_follow_symlinks_outside_tree(self):
		nltk_env._strip_group_other_write(self.root)
		self.assertEqual(_mode(self.outside), 0o666)

	def test_idempotent(self):
		nltk_env._strip_group_other_write(self.root)
		nltk_env._strip_group_other_write(self.root)
		self.assertEqual(_mode(self.file), 0o644)

	def test_missing_root_is_noop(self):
		nltk_env._strip_group_other_write(os.path.join(self.tmp.name, "nope"))
