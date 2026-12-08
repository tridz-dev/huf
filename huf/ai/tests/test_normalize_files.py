"""Unit tests for integration._normalize_files (files passed as a JSON string by form-encoded callers).

Run: bench --site <site> run-tests --app huf --module huf.ai.tests.test_normalize_files
"""
import json
import unittest

from huf.ai.agent.integration import _normalize_files

IMG = {"file_id": "abc", "file_url": "/private/files/a.jpg", "filename": "a.jpg", "is_image": 1}


class TestNormalizeFiles(unittest.TestCase):
    def test_list_passes_through(self):
        self.assertEqual(_normalize_files([IMG]), [IMG])

    def test_json_string_is_parsed(self):
        self.assertEqual(_normalize_files(json.dumps([IMG])), [IMG])

    def test_single_dict_wrapped(self):
        self.assertEqual(_normalize_files(IMG), [IMG])

    def test_garbage_dropped(self):
        for bad in (None, "", "not json", 5, ["x", 1], "[\"x\"]"):
            self.assertIsNone(_normalize_files(bad))
