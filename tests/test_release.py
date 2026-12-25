"""Regression checks for public results and distributable source files."""
from io import BytesIO
import unittest
from zipfile import ZipFile

from tools import package_source, scorecard


class ReleaseChecks(unittest.TestCase):
    def test_ablation_uses_answer_scores(self):
        rows, _ = scorecard.load("main")
        page = (scorecard.ROOT / "README.md").read_text(encoding="utf-8")
        scorecard.check_ablation(rows, page)
        with self.assertRaises(ValueError):
            scorecard.check_ablation(rows, page.replace("### 知识关联消融实验", "### 消融已移除"))
        rows["M00"]["nojoin"] = 1 - rows["M00"]["nojoin"]
        with self.assertRaises(ValueError):
            scorecard.check_ablation(rows, page)

    def test_check_source_package(self):
        with ZipFile(BytesIO(), "w") as archive:
            for name in package_source.REQUIRED:
                archive.writestr(f"{package_source.PREFIX}/{name}", b"")
            self.assertEqual(package_source.check_archive(archive), len(package_source.REQUIRED))
            archive.writestr(f"{package_source.PREFIX}/data/test.sqlite3", b"")
            with self.assertRaisesRegex(ValueError, "Local-only"):
                package_source.check_archive(archive)

    def test_reject_bad_paths_and_credentials(self):
        for name, data, reason in [
            ("../other", b"", "Invalid"),
            ("examples/项目原件/raw.txt", b"", "Local-only"),
            (".runtime/bge/tokenizer.json", b"", "Local-only"),
            (".env", b"", "Local-only"),
            ("config.txt", b"sk-" + b"x" * 32, "possible credential"),
        ]:
            with self.subTest(name), ZipFile(BytesIO(), "w") as archive:
                archive.writestr(f"{package_source.PREFIX}/{name}", data)
                with self.assertRaisesRegex(ValueError, reason):
                    package_source.check_archive(archive)
