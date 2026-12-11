import tempfile
import unittest
from pathlib import Path

import tools


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "a.py").write_text("x = 1\ny = 1\n", encoding="utf-8")

    def test_list_and_read(self):
        self.assertEqual(tools.list_files(self.root), "a.py")
        self.assertEqual(tools.read_file(self.root, "a.py"), "x = 1\ny = 1\n")

    def test_outside_workspace_rejected(self):
        with self.assertRaises(ValueError):
            tools.read_file(self.root, "../secret.txt")

    def test_missing_file_rejected(self):
        with self.assertRaises(ValueError):
            tools.read_file(self.root, "nope.py")

    def test_ambiguous_or_empty_edit_rejected(self):
        for old in ("= 1", "", "zzz"):
            with self.assertRaises(ValueError):
                tools.prepare_edit(self.root, "a.py", old, "q")

    def test_edit_then_write_twice(self):
        new = tools.prepare_edit(self.root, "a.py", "x = 1", "x = 2")
        tools.write_file(self.root, "a.py", new)
        tools.write_file(self.root, "a.py", new)
        self.assertEqual(tools.read_file(self.root, "a.py"), "x = 2\ny = 1\n")


if __name__ == "__main__":
    unittest.main()
