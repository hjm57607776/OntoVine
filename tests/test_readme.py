"""Public entry points must work in an extracted source archive."""
from pathlib import Path
import re
import struct
import unittest
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PAGES = {"en": "README.md", "zh-CN": "README.zh-CN.md"}


class ReadmeTests(unittest.TestCase):
    def test_local_links_and_headings(self):
        for page in PAGES.values():
            body = (ROOT / page).read_text(encoding="utf-8")
            links = re.findall(r"\[[^\]\n]*\]\(([^)\n]+)\)", body)
            self.assertIn(next(name for name in PAGES.values() if name != page), links)
            for link in links:
                url = urlsplit(link)
                if url.scheme or url.netloc:
                    continue
                with self.subTest(page=page, link=link):
                    target = ROOT / (unquote(url.path) or page)
                    self.assertTrue(target.exists(), target)
                    if url.fragment:
                        headings = re.findall(r"^#+ +(.+)$", target.read_text(encoding="utf-8"), re.M)
                        slugs = [re.sub(r"[^\w -]", "", h.strip().lower()).replace(" ", "-")
                                 for h in headings]
                        self.assertIn(unquote(url.fragment), slugs)

    def test_localized_figures(self):
        pairs = {}
        for lang, name in PAGES.items():
            page = (ROOT / name).read_text(encoding="utf-8")
            images = re.findall(r"!\[([^\]]*)\]\(([^)]+)\)", page)
            base = ROOT / "docs"
            if lang != "en":
                base /= lang
            pairs[lang] = {}
            for alt, src in images:
                with self.subTest(lang=lang, image=src):
                    path = ROOT / src
                    self.assertEqual(path.parent, base)
                    self.assertTrue(alt.strip())
                    self.assertNotIn(path.name, pairs[lang])
                    if path.suffix == ".svg":
                        root = ElementTree.parse(path).getroot()
                        self.assertEqual(root.get("lang"), lang)
                        self.assertEqual(bool(re.search(r"[\u4e00-\u9fff]", "".join(root.itertext()))),
                                         lang == "zh-CN")
                        pairs[lang][path.name] = root.attrib["viewBox"]
                    else:
                        with path.open("rb") as f:
                            header = f.read(24)
                        self.assertTrue(header.startswith(b"\x89PNG\r\n\x1a\n"))
                        pairs[lang][path.name] = struct.unpack(">II", header[16:])
        self.assertIn("chat.png", pairs["en"])
        self.assertIn("memory-workbench.png", pairs["en"])
        self.assertIn("correction-path.svg", pairs["en"])
        self.assertEqual(pairs["en"], pairs["zh-CN"])
