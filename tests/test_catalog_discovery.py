"""Targeted checks for metadata discovery and single-pack dispatch."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiwb import catalog, learning
from aiwb.base import WorkError, input_schema


class CatalogDiscovery(unittest.TestCase):
    def setUp(self):
        self.addCleanup(catalog._read_discovery.cache_clear)
        self.addCleanup(catalog._load_pack.cache_clear)
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(directory)
        (self.root / "catalog").mkdir()
        (self.root / "packs").mkdir()
        for pack in ("alpha", "beta"):
            (self.root / "packs" / (pack + ".py")).write_text("", encoding="utf8")
        self.enterContext(patch.object(catalog, "ROOT", self.root))
        self.enterContext(patch.object(catalog, "PACKS", ("alpha", "beta", "absent")))
        self.spec = {
            "summary": "像素缩放", "engine": "fixture", "inputs": {}, "required": [],
            "outputs": ["image"], "tags": ["缩略图"], "example": {}, "trusted_input": True,
        }
        self.records = {
            k: {"name": k, "pack": pack, "summary": self.spec["summary"], "engine": "fixture",
                "tags": ["缩略图"], "requires": [], "scope": ["trusted"],
                "inputSchema": input_schema(self.spec)}
            for k, pack in (("image.scale", "alpha"), ("mesh.draw", "beta"), ("extra.draw", "absent"))
        }
        self.write_index()

    def write_index(self):
        data = {"schema": "aiwb.op/1", "registry": self.records, "count": len(self.records)}
        (self.root / "catalog" / "operations.json").write_text(json.dumps(data), encoding="utf8")

    def test_discovery_and_known_do_not_load_a_pack(self):
        with patch.object(catalog, "_load_pack", side_effect=AssertionError("unexpected import")):
            hits = catalog.find("缩略图", 2)
            self.assertEqual([v["id"] for v in hits], ["image.scale", "mesh.draw"])
            self.assertEqual(catalog.find(" IMAGE.SCALE ", 1), hits[:1])
            self.assertEqual(hits[0]["scopes"], ["trusted"])
            self.assertFalse(catalog.find("absent-unregistered"))
            self.assertEqual(learning.known("image.scale"), "image.scale")
            self.assertEqual(learning.known("extra.draw"), "workbench")
            self.assertIsNone(catalog.lookup("extra.draw"))

    def test_alias_can_resolve_only_its_published_owner(self):
        module = SimpleNamespace(SPECS={"image.scale": self.spec})
        with patch.object(catalog, "_load_pack", return_value=module) as loader:
            spec, mod = catalog.entry("image.scale")
            self.assertIs(spec, self.spec)
            self.assertIs(mod, module)
            loader.assert_called_once_with(self.root, "alpha")

    def test_changed_scope_or_schema_cannot_authorize_execution(self):
        for field, value in (("trusted_input", False), ("requires", ["missing"]),
                             ("inputs", {"unexpected": {"type": "string"}})):
            with self.subTest(field=field):
                live = {**self.spec, field: value}
                with patch.object(catalog, "_load_pack", return_value=SimpleNamespace(SPECS={"image.scale": live})):
                    with self.assertRaises(WorkError) as raised:
                        catalog.entry("image.scale")
                    self.assertEqual(raised.exception.code, "invalid_catalog")

    def test_new_metadata_invalidates_cache_and_unknown_pack_fails_closed(self):
        self.assertIn("image.scale", catalog.discovery())
        self.records["image.scale"]["summary"] = "new distinct summary"
        self.write_index()
        self.assertEqual(catalog.find("image.scale", 1)[0]["summary"], "new distinct summary")
        self.records["image.scale"]["pack"] = "../foreign"
        self.write_index()
        with patch.object(catalog, "_load_pack", side_effect=AssertionError("unexpected import")):
            with self.assertRaises(WorkError) as raised:
                catalog.entry("image.scale")
            self.assertEqual(raised.exception.code, "invalid_catalog")

    def test_wrong_module_origin_is_rejected_before_import(self):
        with patch.object(catalog.importlib.util, "find_spec", return_value=SimpleNamespace(origin="wrong.py")), \
             patch.object(catalog.importlib, "import_module", side_effect=AssertionError("unexpected import")):
            with self.assertRaises(WorkError) as raised:
                catalog.entry("image.scale")
            self.assertEqual(raised.exception.code, "invalid_catalog")
