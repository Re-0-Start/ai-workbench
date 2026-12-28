"""Offline regressions for the local ezdxf geometry-only startup change."""
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tests.support import Sandbox
from packs import cad


class CadFontLoading(unittest.TestCase):
    def setUp(self):
        from ezdxf.fonts import fonts
        self.fonts = fonts
        # Restore any instance installed by earlier tests in this interpreter.
        self.previous = vars(fonts).pop("font_manager", None)
        self.addCleanup(self.restore)

    def restore(self):
        vars(self.fonts).pop("font_manager", None)
        if self.previous is not None:
            self.fonts.font_manager = self.previous

    def test_geometry_has_no_font_dependency(self):
        import ezdxf
        with tempfile.TemporaryDirectory() as directory, patch.object(
            self.fonts, "_load_font_manager", side_effect=AssertionError("unexpected font I/O")
        ) as load:
            ctx = Sandbox(Path(directory))
            report = cad.run("cad.panel", {
                "width_mm": 24, "height_mm": 18, "thickness_mm": 1.5, "radius_mm": 2,
                "holes": [{"x_mm": 12, "y_mm": 9, "diameter_mm": 4}],
            }, ctx)
            drawing = cad.run("cad.dxf_inspect", {"src": report["dxf"]}, ctx)
            self.assertEqual(drawing["entities"], {"LINE": 4, "ARC": 4, "CIRCLE": 1})
            self.assertAlmostEqual(drawing["length"], report["perimeter_mm"], places=6)
            self.assertFalse(ezdxf.readfile(report["dxf"]).audit().has_errors)
            load.assert_not_called()
            self.assertNotIn("font_manager", vars(self.fonts))

    def test_concurrent_first_use_and_explicit_reload(self):
        f = self.fonts
        self.assertIn("font_manager", dir(f))
        self.assertIn("font_manager", f.__all__)
        with patch.object(f, "_load_font_manager") as load:
            with ThreadPoolExecutor(max_workers=6) as pool:
                managers = list(pool.map(lambda _: f.font_manager, range(24)))
            first = managers[0]
            self.assertIsInstance(first, f.FontManager)
            self.assertTrue(all(m is first for m in managers))
            load.assert_called_once_with(first)
            from ezdxf.fonts.fonts import font_manager
            self.assertIs(font_manager, first)
            f.load()
            self.assertEqual(load.call_count, 2)
            self.assertIs(f.font_manager, first)

    def test_failure_does_not_publish_a_partial_manager(self):
        f = self.fonts
        with patch.object(f, "_load_font_manager", side_effect=[OSError("fixture"), None]) as load:
            with self.assertRaisesRegex(OSError, "fixture"):
                f.find_best_match(family="Fixture")
            self.assertNotIn("font_manager", vars(f))
            self.assertIsInstance(f.font_manager, f.FontManager)
            self.assertEqual(load.call_count, 2)

    def test_manual_cache_build_uses_original_object(self):
        f = self.fonts
        with patch.object(f, "_build_font_manager_cache") as build, patch.object(f, "_load_font_manager") as load:
            target = Path("synthetic.json")
            f.build_font_manager_cache(target)
            build.assert_called_once_with(target, f.font_manager)
            load.assert_not_called()
            with self.assertRaises(AttributeError):
                getattr(f, "not_a_font_api")
