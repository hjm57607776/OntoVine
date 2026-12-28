"""Regression checks for public results and distributable source files."""
from io import BytesIO
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from xml.etree import ElementTree

from tools import package_source, scorecard


class ReleaseChecks(unittest.TestCase):
    def test_ablation_uses_answer_scores(self):
        for lang, filename in scorecard.LANGUAGES.items():
            with self.subTest(lang=lang):
                rows, _ = scorecard.load("main")
                page = (scorecard.ROOT / filename).read_text(encoding="utf-8")
                scorecard.check_ablation(rows, page, lang)
                heading = "### Knowledge-link ablation" if lang == "en" else "### 知识关联消融实验"
                with self.assertRaises(ValueError):
                    scorecard.check_ablation(rows, page.replace(heading, "### Removed"), lang)
                rows["M00"]["nojoin"] = 1 - rows["M00"]["nojoin"]
                with self.assertRaises(ValueError):
                    scorecard.check_ablation(rows, page, lang)

    def test_chart_translations_share_values_and_geometry(self):
        for name in ("multihop.svg", "answer-ranking.svg", "retrieval-coverage.svg"):
            with self.subTest(chart=name):
                figures = []
                for lang, filename in scorecard.LANGUAGES.items():
                    folder = scorecard.ROOT / "docs"
                    if lang != "en":
                        folder /= lang
                    chart = folder / name
                    page = (scorecard.ROOT / filename).read_text(encoding="utf-8")
                    images = re.findall(r"!\[[^]]*\]\(([^)]+)\)", page)
                    self.assertEqual([src for src in images if src.endswith("/" + name)],
                                     [chart.relative_to(scorecard.ROOT).as_posix()])
                    root = ElementTree.parse(chart).getroot()
                    self.assertEqual(root.get("lang"), lang)
                    text = "".join(root.itertext())
                    if lang == "en":
                        self.assertNotRegex(text, r"[\u4e00-\u9fff]")
                    else:
                        self.assertRegex(text, r"[\u4e00-\u9fff]")
                    figures.append([
                        (n.tag, n.attrib, re.findall(r"[0-9]+(?:[.,][0-9]+)*%?", n.text or ""))
                        for n in root.iter() if n.tag.endswith(("}title", "}desc", "}text", "}rect", "}path"))
                    ])
                self.assertEqual(*figures)

    def test_check_source_package(self):
        with ZipFile(BytesIO(), "w") as archive:
            for name in package_source.REQUIRED:
                archive.writestr(f"{package_source.PREFIX}/{name}", b"")
            self.assertEqual(package_source.check_archive(archive), len(package_source.REQUIRED))
            archive.writestr(f"{package_source.PREFIX}/data/test.sqlite3", b"")
            with self.assertRaisesRegex(ValueError, "Local-only"):
                package_source.check_archive(archive)

    def test_chat_parser_and_browser_test_must_ship(self):
        for missing in ("team_memory/chat_file_text.py", "tests/chat.cjs", "web/chat.js"):
            with self.subTest(missing), ZipFile(BytesIO(), "w") as archive:
                for name in package_source.REQUIRED - {missing}:
                    archive.writestr(f"{package_source.PREFIX}/{name}", b"")
                with self.assertRaisesRegex(ValueError, re.escape(missing)):
                    package_source.check_archive(archive)

    def test_snapshot_browser_uses_extraction_directory_and_filtered_environment(self):
        with TemporaryDirectory() as tmp, patch("tools.package_source.subprocess.run") as run, \
                patch.dict("os.environ", {"ONTOVINE_PASSWORD": "test-only", "PYTHONPATH": "local"}):
            folder = Path(tmp)
            package_source.verify_snapshot(folder)
            self.assertIn("tests.test_chat_files", run.call_args.args[0])
            self.assertNotIn("node", [call.args[0][0] for call in run.call_args_list])
            package_source.verify_snapshot(folder, browser=True)
            self.assertEqual(run.call_args.args[0], ["node", "tests/chat.cjs"])
            options = run.call_args.kwargs
            self.assertEqual(options["cwd"], folder)
            self.assertTrue(options["check"])
            self.assertTrue((folder / "artifacts/screenshots").is_dir())
            self.assertNotIn("ONTOVINE_PASSWORD", options["env"])
            self.assertNotIn("PYTHONPATH", options["env"])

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
