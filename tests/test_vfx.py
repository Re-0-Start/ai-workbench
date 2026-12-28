"""Procedural fixtures, numeric checks and a real H.264 round trip."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile
import io

from tests.support import Sandbox, ROOT
from aiwb.base import input_schema, validate
from packs import vfx

try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = None

_FF = next((ROOT / "vendor/imageio_ffmpeg/binaries").glob("ffmpeg-*.exe"), None)


@unittest.skipUnless(np is not None, "Pillow and NumPy required")
class VfxTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.ctx = Sandbox(self.base, {"ffmpeg": _FF} if _FF else {})
        self.step = 0

    def render(self, op, **params):
        self.step += 1
        self.ctx.output = self.base / f"out_{self.step}"
        self.ctx.output.mkdir()
        key = "vfx." + op
        out = vfx.run(key, params, self.ctx)
        json.dumps(out, allow_nan=False)
        self.assertTrue(set(vfx.SPECS[key]["outputs"]) <= set(out))
        return out

    def create(self, rgb, path="plate.png"):
        Image.fromarray(np.asarray(rgb, np.uint8)).save(self.base / path)
        return path

    def read(self, path):
        with Image.open(path) as im:
            return np.asarray(im.convert("RGBA"))

    def test_examples_and_validation(self):
        for spec in vfx.SPECS.values():
            validate(spec["example"], input_schema(spec))
        for op, params in [
            ("field", {"phase": float("nan")}), ("field", {"seed": True}),
            ("field", {"hot": "blue"}), ("loop", {"width": 321}),
            ("loop", {"height": 2160, "width": 3840, "frame_count": 165}),
            ("shot", {"src": "absent.mp4", "flare": {"x": 0.4, "eval": 1}}),
            ("bloom", {"src": "../outside.png"}), ("nothing", {}),
        ]:
            with self.subTest(op=op), self.assertRaises(ValueError):
                self.render(op, **params)

    def test_bloom_threshold_spill_alpha_and_mask(self):
        rgb = np.full((81, 113, 4), 255, np.uint8)
        rgb[..., :3] = 14
        rgb[39:42, 55:58, :3] = 255
        rgb[22, 13, :] = (255, 255, 255, 0)
        src = self.create(rgb)
        out = self.render("bloom", src=src, radius=.08, halation=1.0)
        lit = self.read(out["image"])
        light = self.read(out["light"])
        self.assertGreater(lit[40, 60, 0], lit[40, 60, 2])
        self.assertGreater(lit[40, 60, 2], 14)
        self.assertGreater(light[40, 60, 0], light[40, 78, 0])
        self.assertLess(light[22, 13, 0], 2)
        mask = np.zeros(rgb.shape[:2], np.uint8)
        mask[:, :56] = 255
        masked = self.render("bloom", src=src, mask=self.create(mask, "mask.png"))
        np.testing.assert_array_equal(self.read(masked["image"])[:, 56:], rgb[:, 56:])
        np.testing.assert_array_equal(self.read(self.render("bloom", src=src, strength=0)["image"]), rgb)
        with self.assertRaises(ValueError):
            self.render("bloom", src=src, mask=self.create(mask[12:], "m.png"))

    def test_bloom_extends_partial_coverage_without_leaking_invisible_rgb(self):
        source = np.full((67, 67, 4), 255, np.uint8)
        source[..., 3] = 0
        source[31:36, 31:36, :] = (0, 255, 0, 180)
        result = self.render("bloom", src=self.create(source), halation=0)
        image = self.read(result["image"])
        self.assertGreater(image[33, 36, 3], 0)
        self.assertEqual(image[33, 36, 1], 255)
        self.assertTrue((self.read(result["light"])[..., 0] == 0).all())
        self.assertEqual(image[0, 0, 3], 0)

    def test_beams_follow_the_gobo_instead_of_all_opaque_pixels(self):
        black = np.zeros((110, 160, 3), np.uint8)
        gate = np.zeros(black.shape[:2], np.uint8)
        gate[15:30, 76:84] = 255
        params = {"src": self.create(black), "x": .5, "y": 0, "reach": .95}
        empty = self.render("rays", **params)
        self.assertFalse(self.read(empty["light"])[..., :3].any())
        out = self.render("rays", **params, gobo=self.create(gate, "gate.png"))
        lit = self.read(out["light"])
        self.assertGreater(lit[62, 80, 0], 28)
        self.assertLess(lit[62, 15, 0], 3)
        self.assertGreater(lit[62, 80, 0], lit[62, 80, 2])

    def test_flare_star_streak_and_reflected_ghost(self):
        src = self.create(np.zeros((160, 240, 3)))
        core = self.render("flare", src=src, x=.25, y=.25, ghosts=0, streak=0)
        flare = self.render("flare", src=src, x=.25, y=.25, ghosts=1, streak=1)
        lit, ref = (self.read(r["light"])[..., :3].astype(float) for r in (flare, core))
        self.assertGreater(lit[40, 60].mean(), 205)
        self.assertGreater(lit[40, 135].mean(), ref[40, 135].mean()+10)
        self.assertGreater((lit-ref)[94:, 140:].max(), 20)
        self.assertGreater(lit[:80, :120].mean(), lit[80:, 120:].mean())

    def test_periodic_motion_is_seeded_and_continuous(self):
        def frame(seed, phase, **other):
            return self.read(self.render("field", width=240, height=136, seed=seed,
                                         phase=phase, **other)["image"])[..., :3]
        f = frame(7, 0)
        np.testing.assert_array_equal(f, frame(7, 1))
        self.assertGreater(float(np.abs(f.astype(float)-frame(6, 0)).mean()), 2)
        before = np.abs(f.astype(float)-frame(7, .99)).mean()
        after = np.abs(f.astype(float)-frame(7, .01)).mean()
        self.assertGreater(before, .1)
        self.assertLess(max(before, after), min(before, after)*1.8)
        self.assertGreater(np.abs(f.astype(float)-frame(7, .37)).mean(), 2*before)
        self.assertTrue((frame(7, .5, strength=0) == 0).all())

    def test_each_component_evolves_and_an_existing_plate_sets_size(self):
        params = dict(dust=0, bokeh=0, mist=0, trails=0)
        plate = self.create(np.zeros((114, 194, 3)), "背景.png")
        for k in params:
            with self.subTest(k=k):
                images = []
                for phase in [.2, .7]:
                    out = self.render("field", src=plate, phase=phase, **{**params, k: 1})
                    self.assertEqual([out["width"], out["height"]], [194, 114])
                    images.append(self.read(out["image"])[..., :3])
                self.assertGreater(float(np.abs(images[0].astype(float)-images[1]).mean()), .3)
        with self.assertRaises(ValueError):
            self.render("field", src=plate, width=224)

    def test_overlay_alpha_matches_the_light_pass_over_srgb_black(self):
        result = self.render("field", width=192, height=112, seed=29)
        layer = self.read(result["overlay"])
        self.assertLess(int(layer[..., 3].min()), 25)
        self.assertGreater(int(layer[..., 3].max()), 170)
        black = layer[..., :3].astype(float)*layer[..., 3:]/255
        np.testing.assert_allclose(black, self.read(result["light"])[..., :3], atol=.55)

    def test_lut_channel_bounds_at_high_contrast(self):
        table = self.render("lut_create", look="identity", size=9, contrast=2, saturation=2)
        points = np.loadtxt(table["lut"], skiprows=4)
        np.testing.assert_array_equal(points[8], [1, 0, 0])
        np.testing.assert_array_equal(points[-1], [1, 1, 1])

    def test_cube_identity_presets_and_red_fastest(self):
        rgb = np.random.default_rng(23).integers(0, 256, size=(60, 64, 4), dtype=np.uint8)
        src = self.create(rgb)
        lut = self.render("lut_create", size=9, look="identity")
        table = np.loadtxt(lut["lut"], skiprows=4)
        self.assertEqual(table.shape, (9**3, 3))
        np.testing.assert_allclose(table[1], [.125, 0, 0])
        out = self.render("lut_apply", src=src, lut=lut["lut"])
        np.testing.assert_array_equal(self.read(out["image"]), rgb)
        tone = self.render("lut_create", size=17, look="copper", contrast=1.04, saturation=.92)
        graded = self.read(self.render("lut_apply", src=src, lut=tone["lut"])["image"])
        np.testing.assert_array_equal(graded[..., 3], rgb[..., 3])
        self.assertGreater(np.abs(graded[..., :3].astype(float) - rgb[..., :3]).mean(), 6)
        np.testing.assert_array_equal(
            self.read(self.render("lut_apply", src=src, lut=tone["lut"], mix=0)["image"]), rgb)

    def test_cube_custom_domain_tetrahedral_sampling_and_mask(self):
        # A table whose red value is one only at the upper corner samples to
        # min(r,g,b) with tetrahedral interpolation, not their product.
        src = self.create([[[127, 191, 102], [255, 255, 255], [75, 45, 210]]])
        data = ("# local test\nDOMAIN_MIN 0 0 0.2\nDOMAIN_MAX 1 1 1\nLUT_3D_SIZE 2\n"
                + "0 0 0\n" * 7 + "1 0.5 0 # last point\n")
        (self.base/"corner.cube").write_text(data, encoding="utf-8-sig")
        mask = self.create([[255, 255, 0]], "mask.png")
        out = self.render("lut_apply", src=src, lut="corner.cube", mask=mask)
        np.testing.assert_allclose(self.read(out["image"])[0, :, :3],
                                   [[64, 32, 0], [255, 128, 0], [75, 45, 210]], atol=1)

    def test_reject_invalid_or_unsafe_cube_data(self):
        src = self.create(np.zeros((1, 2, 3)))
        grid = "LUT_3D_SIZE 2\n" + "0 1 0\n" * 8
        cases = [grid[:-7], "LUT_1D_SIZE 2\n", "LUT_3D_SIZE 100000\n",
                 "TITLE bad\n" + grid, "DOMAIN_MIN 0 1 0\n"+grid,
                 "LUT_3D_SIZE 2\n" + grid, grid+"1 2 3\n",
                 grid.replace("0 1 0", "0 NaN 0"), grid.replace("0 1 0", "1e88 0 1"),
                 "INCLUDE other.cube\n"+grid, "x"*2000]
        for i, data in enumerate(cases):
            (self.base/"bad.cube").write_text(data, encoding="utf-8")
            with self.subTest(i=i), self.assertRaises(ValueError):
                self.render("lut_apply", src=src, lut="bad.cube")

    def ffmpeg(self, *args):
        proc = subprocess.run([str(_FF), "-hide_banner", "-nostdin", "-loglevel", "error",
                               *map(str, args)], cwd=self.base, capture_output=True, timeout=45,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(proc.returncode, 0, proc.stderr[:400])
        return proc.stdout

    @unittest.skipUnless(_FF, "Bundled FFmpeg required")
    def test_cube_matches_independent_ffmpeg_tetrahedral_interpolation(self):
        src = self.create(np.random.default_rng(782).integers(0, 256, (48, 96, 3), np.uint8))
        lut = self.render("lut_create", size=17, contrast=1.11, saturation=1.17)
        expected = self.read(self.render("lut_apply", src=src, lut=lut["lut"])["image"])[..., :3]
        data = self.ffmpeg("-i", src, "-vf", "lut3d=file=out_1/look.cube:interp=tetrahedral",
                           "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
        actual = np.frombuffer(data, np.uint8).reshape(expected.shape)
        np.testing.assert_allclose(expected, actual, atol=1)

    @unittest.skipUnless(_FF, "Bundled FFmpeg required")
    def test_loop_png_matches_still_and_video_reads_back(self):
        params = dict(width=192, height=108, seed=172, phase=.2)
        out = self.render("loop", **params, frame_count=12, fps=12, png_zip=True)
        self.assertEqual(out["frame_count"], 12)
        self.assertAlmostEqual(out["duration"], 1, places=2)
        self.assertFalse(out["has_audio"])
        still = self.render("field", **params)
        first = self.read(out["preview"])
        np.testing.assert_array_equal(self.read(still["image"]), first)
        with zipfile.ZipFile(out["frames_zip"]) as archive:
            self.assertEqual(len(archive.namelist()), 12)
            with Image.open(io.BytesIO(archive.read("frame_0000.png"))) as im:
                np.testing.assert_array_equal(np.asarray(im.convert("RGBA")), first)
            with Image.open(io.BytesIO(archive.read("frame_0011.png"))) as im:
                self.assertFalse(np.array_equal(np.asarray(im.convert("RGBA")), first))
        data = self.ffmpeg("-i", out["video"], "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
        frames = np.frombuffer(data, np.uint8).reshape(-1, 108, 192, 3)
        self.assertEqual(len(frames), 12)
        self.assertLess(np.abs(frames[0].astype(float)-first[..., :3]).mean(), 7)
        self.assertGreater(np.abs(frames[1].astype(float)-frames[8]).mean(), 4)
        self.assertFalse(list(Path(out["video"]).parent.glob("*.raw")))

    @unittest.skipUnless(_FF, "Bundled FFmpeg required")
    def test_transparent_loop_output_keeps_movie_and_png_pass_separate(self):
        settings = dict(width=128, height=72, seed=14, phase=.08)
        result = self.render("loop", **settings, frame_count=5, transparent=True)
        overlay = self.read(self.render("field", **settings)["overlay"])
        with zipfile.ZipFile(result["frames_zip"]) as archive:
            with Image.open(io.BytesIO(archive.read("frame_0000.png"))) as im:
                self.assertEqual(im.mode, "RGBA")
                np.testing.assert_array_equal(np.asarray(im), overlay)
        src = self.create(np.zeros((72, 128, 3)))
        with self.assertRaises(ValueError):
            self.render("loop", src=src, frame_count=5, transparent=True)

    @unittest.skipUnless(_FF, "Bundled FFmpeg required")
    def test_shot_preserves_sound_and_processes_selected_frames(self):
        self.ffmpeg("-f", "lavfi", "-i", "color=c=black:s=192x108:r=12:d=1.5",
                    "-f", "lavfi", "-i", "sine=f=300:d=1.5", "-c:v", "libx264",
                    "-threads", "2", "-c:a", "aac", "shot.mp4")
        lut = self.render("lut_create", size=5, look="identity")
        out = self.render("shot", src="shot.mp4", start=.25, end=1.25, fps=12,
                          bloom={}, rays={}, field={"seed": 7}, flare={"x": .4, "y": .2},
                          look={"lut": lut["lut"]})
        self.assertEqual(out["frame_count"], 12)
        self.assertAlmostEqual(out["duration"], 1, delta=.04)
        self.assertTrue(out["has_audio"])
        data = self.ffmpeg("-i", out["video"], "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
        frames = np.frombuffer(data, np.uint8).reshape(-1, 108, 192, 3)
        self.assertEqual(len(frames), 12)
        self.assertGreater(float(frames[1, 21, 77].mean()), 200)
        self.assertGreater(np.abs(frames[1].astype(float)-frames[8]).mean(), 3)
        audio = self.ffmpeg("-i", out["video"], "-map", "0:a:0", "-f", "s16le", "-")
        self.assertGreater(np.frombuffer(audio, "<i2").max(), 500)
        for options in [{}, {"field": {}, "end": 10}, {"bloom": {}, "start": 1, "end": .75}]:
            with self.assertRaises(ValueError):
                self.render("shot", src="shot.mp4", **options)


if __name__ == "__main__":
    unittest.main()
