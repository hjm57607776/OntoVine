from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import models


class LocalModelsTest(unittest.TestCase):
    def test_partial_or_unverified_input_cannot_replace_existing_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(models, "urlopen") as network, redirect_stdout(StringIO()):
            root = Path(tmp)
            target = root / "runtime" / "bge"
            source = root / "input" / "bge"
            target.mkdir(parents=True)
            source.mkdir(parents=True)
            digests = {key: sha256(key.encode()).hexdigest() for key in ("a", "b")}
            with patch.dict(models.MODELS, zh=("fixed", target, digests)):
                (target / "a").write_bytes(b"old")
                (source / "a").write_bytes(b"a")
                (source / "b").write_bytes(b"wrong")
                with self.assertRaises(ValueError):
                    models.install("zh", source=source.parent)
                self.assertEqual((target / "a").read_bytes(), b"old")
                with self.assertRaises(ValueError):
                    models.install("zh")
                (source / "b").write_bytes(b"b")
                models.install("zh", source=source.parent)
                models.install("zh")
                self.assertEqual((target / "a").read_bytes(), b"a")
                self.assertEqual((target / "b").read_bytes(), b"b")
                network.assert_not_called()
