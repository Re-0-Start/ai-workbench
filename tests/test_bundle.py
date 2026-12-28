import unittest, tempfile, zipfile, json, subprocess, sys
from pathlib import Path
from tests.support import ROOT
from aiwb.base import WorkError, hashfile


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / "aiwb/bundle.py").is_file(), "portable package builder missing")
        from aiwb import bundle

        self.b = bundle
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)

    def test_secret_cache_local_access_and_runtime_side_effects_excluded(self):
        for p in (
            "state/experience.sqlite3",
            "state/reviews/abc.json",
            "config.local.json",
            ".env",
            "other/mystery.txt",
            "resources/quality/.fetch/npm-cache/foo",
            "examples/vfx/review/a.png",
            "resources/speech/.env",
            "examples/defense/private.log",
            "aiwb/__pycache__/state.pyc",
            "vendor/bin/pip",
            "AIWB-output/videos/final.mp4",
            "runs/alpha.json",
            "engines/a/hi.py",
        ):
            with self.subTest(path=p):
                self.assertIsNone(self.b.destination(Path(p), "full"))
        for p in (
            "runtime/python.exe",
            "vendor_js/node_modules/three/build/three.core.js",
            "vendor_js/node_modules/three/build/three.module.js",
            "bin/node.exe",
            "vendor/imageio_ffmpeg/binaries/ffmpeg.exe",
            "resources/speech/win-x64/ggml.dll",
            "resources/speech/ggml-base-q5_1.bin",
            "resources/quality/ruff/ruff.exe",
            "resources/ocr/chi_sim.traineddata.gz",
            "aiwb/cli.py",
            "wb.py",
            "docs/products.md",
            "examples/defense/events.log",
        ):
            with self.subTest(path=p):
                self.assertEqual(self.b.destination(Path(p), "full"), p)

    def test_windows_contains_companion_dlls_for_barcode_reader(self):
        self.assertTrue(self.b.destination(Path("vendor/zxing_cpp.libs/helper.dll"), "windows"))

    def test_light_vendor_binary_suffixes_by_profile(self):
        for ext in ("dll", "pyd", "so", "exe", "wasm", "bin", "dylib"):
            for suffix in (ext, ext.upper(), ext.capitalize()):
                name = f"vendor/colorama/native.{suffix}"
                with self.subTest(path=name):
                    self.assertEqual(self.b.destination(Path(name), "windows"), name)
                    self.assertEqual(self.b.destination(Path(name), "full"), name)
                    self.assertIsNone(self.b.destination(Path(name), "core"))

    def test_light_vendor_files_in_archive_and_manifest(self):
        root = self.d / "source"
        package = root / "vendor/colorama"
        package.mkdir(parents=True)
        (root / "runtime").mkdir()
        (root / "runtime/python.exe").write_text("placeholder", "utf-8")
        (root / "vendor/imageio_ffmpeg").mkdir()
        files = ("__init__.py", "native.dLl", "native.pYd", "native.sO")
        for name in (*files, "ignored.whl"):
            (package / name).write_text("placeholder", "utf-8")

        native_files = {"runtime/python.exe"} | {"vendor/colorama/" + name for name in files}
        for profile, expected in (
            ("core", {"portable_lib/colorama/__init__.py"}),
            ("windows", native_files),
            ("full", native_files),
        ):
            with self.subTest(profile=profile):
                result = self.b.build(profile, self.d / "out", root=root)
                with zipfile.ZipFile(result["file"]) as z:
                    manifest = json.loads(z.read("AI工作台/release.json"))
                    self.assertEqual(set(manifest["files"]), expected)
                    members = ["AI工作台/" + name for name in expected | {"release.json"}]
                    self.assertCountEqual(z.namelist(), members)

    def test_integrity_detects_missing_or_modified_file(self):
        self.assertRaises(WorkError, self.b.verify, self.d)
        sample = self.d / "wb.py"
        sample.write_text("print(1)", "utf-8")
        original = self.b.inventory({sample: "wb.py"}, "fixture")
        (self.d / "release.json").write_text(json.dumps(original), "utf-8")
        self.assertTrue(self.b.verify(self.d)["verified"])
        sample.write_text("print(2)", "utf-8")
        self.assertEqual(self.b.verify(self.d)["changed"], ["wb.py"])
        sample.unlink()
        self.assertEqual(self.b.verify(self.d)["missing"], ["wb.py"])

    def test_relocate_core_with_no_site_packages(self):
        folder = self.d / "USB 工作台"
        result = self.b.build("core", folder)
        zfile = Path(result["file"])
        self.assertEqual(result["sha256"], hashfile(zfile))
        with zipfile.ZipFile(zfile) as z:
            names = z.namelist()
            self.assertFalse(any(s.lower().endswith((".pyd", ".exe", ".dll", ".whl")) for s in names))
            self.assertTrue(all(s.startswith("AI工作台/") for s in names))
            z.extractall(folder / "测试")
        p = folder / "测试/AI工作台"
        self.assertTrue(self.b.verify(p)["verified"])

        def cmd(*args):
            response = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(p / "wb.py"), *args],
                capture_output=True,
                encoding="utf-8",
                cwd=self.d,
                timeout=40,
            )
            self.assertEqual(response.returncode, 0, (response.stdout + response.stderr)[:800])
            return json.loads(response.stdout)

        d = cmd("doctor")
        self.assertEqual(d["failed_packs"], {})
        self.assertIn("defense.checksum", d["ready"])
        self.assertIn("prompt.compose", d["ready"])
        self.assertIn("flower.paint", d["unavailable"])
        (self.d / "map.txt").write_text("#####\n#S.E#\n#####\n", "utf-8")
        self.assertTrue(
            cmd("run", "game.level_check", "--json", '{"level":"map.txt"}')["result"]["solvable"]
        )
        self.assertIn("prompt.compose", [i["id"] for i in cmd("find", "提示词")["matches"]])
        self.assertTrue(
            cmd("run", "prompt.compose", "--json", '{"model":"GPT","task":"完成离线验证"}')["ok"]
        )
