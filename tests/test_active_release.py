"""Independent integrity checks for a developer-installed overlay."""
import argparse
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from aiwb import bundle
from aiwb.base import WorkError


class ActiveRelease(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.docs = self.root / "docs"
        self.docs.mkdir()
        (self.root / "wb.py").write_text("# baseline\n", encoding="utf8")
        (self.docs / "old.md").write_text("original", encoding="utf8")
        base = bundle.inventory(bundle.selected("full", self.root), "full")
        self.base = self.root / "release.json"
        self.base.write_text(json.dumps(base), encoding="utf8")
        self.original = self.base.read_bytes()
        (self.root / "wb.py").write_text("# updated\n", encoding="utf8")
        (self.docs / "new.md").write_text("new", encoding="utf8")
        records = bundle.inventory(bundle.selected("full", self.root), "full")["files"]
        self.payload = {
            "schema": "aiwb.active/1", "version": "local-test-1",
            "base_sha256": sha256(self.original).hexdigest(),
            "files": {name: records[name] for name in ("wb.py", "docs/new.md")},
        }
        self.active = self.root / "release.active.json"

    def write_active(self):
        self.active.write_text(json.dumps(self.payload), encoding="utf8")
        return sha256(self.active.read_bytes()).hexdigest()

    def test_overlay_is_explicit_and_pin_checks_bytes(self):
        historical = bundle.verify(self.root)
        self.assertEqual(historical["changed"], ["wb.py"])
        self.assertEqual(historical["unexpected"], ["docs/new.md"])
        pin = self.write_active()
        result = bundle.verify_active(self.root, pin)
        self.assertTrue(result["verified"])
        self.assertEqual((result["version"], result["files"], result["manifest_sha256"]),
                         ("local-test-1", 3, pin))
        self.assertEqual(bundle.verify(self.root), historical)
        self.assertEqual(self.base.read_bytes(), self.original)
        with self.assertRaises(WorkError):
            bundle.verify_active(self.root, "0" * 64)
        self.base.write_bytes(self.original + b"\n")
        with self.assertRaises(WorkError):
            bundle.verify_active(self.root, pin)

    def test_changed_missing_unexpected(self):
        self.write_active()
        # Matching length makes this a digest check.
        (self.root / "wb.py").write_text("# changed\n", encoding="utf8")
        (self.docs / "old.md").unlink()
        (self.docs / "unlisted.md").write_text("extra", encoding="utf8")
        result = bundle.verify_active(self.root)
        self.assertFalse(result["verified"])
        self.assertEqual(result["changed"], ["wb.py"])
        self.assertEqual(result["missing"], ["docs/old.md"])
        self.assertEqual(result["unexpected"], ["docs/unlisted.md"])

    def test_invalid_or_missing_overlay_does_not_fall_back(self):
        with self.assertRaises(WorkError) as missing:
            bundle.verify_active(self.root)
        self.assertEqual(missing.exception.code, "missing_manifest")
        records = self.payload["files"]
        for bad in ("../outside.py", "state/private.json", "docs/../old.md",
                    "docs//old.md", "docs/OLD.md", "docs/x:stream", "docs/NUL"):
            with self.subTest(path=bad):
                self.payload["files"] = {**records, bad: records["wb.py"]}
                self.write_active()
                with self.assertRaises(WorkError) as caught:
                    bundle.verify_active(self.root)
                self.assertEqual(caught.exception.code, "bad_manifest")
        self.payload["files"] = {**records, "docs/old.md": None}
        self.write_active()
        with self.assertRaises(WorkError):
            bundle.verify_active(self.root)

    def test_cli_keeps_failure_details_without_history(self):
        parser = argparse.ArgumentParser()
        bundle.register(parser.add_subparsers())
        args = parser.parse_args(["verify", "--active"])
        pin = self.write_active()
        (self.docs / "old.md").unlink()
        stream = StringIO()
        verify = bundle.verify_active
        with patch.object(bundle, "verify_active", side_effect=lambda **kw: verify(self.root, **kw)):
            with redirect_stdout(stream), self.assertRaises(SystemExit) as stopped:
                args.handler(args)
        self.assertEqual(stopped.exception.code, 2)
        report = json.loads(stream.getvalue())
        self.assertFalse(report["ok"])
        self.assertEqual(report["error"]["code"], "integrity")
        self.assertEqual(report["error"]["missing"], ["docs/old.md"])
        self.assertEqual(report["error"]["manifest_sha256"], pin)
        self.assertFalse((self.root / "state").exists())
