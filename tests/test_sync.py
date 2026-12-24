"""Unit tests for read-only parity checks. No real installation required."""
from pathlib import Path
import runpy
import tempfile
import unittest

sync = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools/check_skill_sync.py"))


class Sync(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.a, self.b = Path(d.name) / "a", Path(d.name) / "b"
        self.name = sync["NAMES"][0]
        for i, name in enumerate(sync["NAMES"]):
            for folder in (self.a / name, self.b / str(i)):
                folder.mkdir(parents=True)
                (folder / "SKILL.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")

    def test_changes_and_extras(self):
        b = self.b / "0"
        (b / "__pycache__").mkdir()
        (b / "__pycache__" / "cache.pyc").write_bytes(b"xx")
        self.assertTrue(sync["compare"](self.a, self.b)[self.name]["一致"])
        (self.a / self.name / "only.md").write_bytes(b"a")
        (b / "local.md").write_bytes(b"b")
        with (b / "SKILL.md").open("ab") as f:
            f.write(b"v2")
        result = sync["compare"](self.a, self.b)[self.name]
        self.assertFalse(result["一致"])
        self.assertEqual(result["内容不同"], ["SKILL.md"])
        self.assertEqual(result["仅在安装端"], ["local.md"])
        self.assertEqual(result["仅在仓库"], ["only.md"])
        self.assertTrue((b / "local.md").exists())

    def test_duplicate_names_and_absence(self):
        (self.b / "1/SKILL.md").write_bytes((self.b / "0/SKILL.md").read_bytes())
        result = sync["compare"](self.a, self.b)
        self.assertEqual([r["安装目录匹配数"] for r in result.values()], [2, 0])
        self.assertFalse(any(r["一致"] for r in result.values()))
