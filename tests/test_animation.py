"""Isolated cel, vector, timing, storyboard and film export tests."""
import csv
import io
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile

from tests.support import Sandbox, ROOT
from packs import animation
from PIL import Image, ImageChops, ImageDraw


def _decode(path):
    frames, times = [], []
    with Image.open(path) as movie:
        for i in range(movie.n_frames):
            movie.seek(i)
            frames.append(movie.convert("RGBA"))
            times.append(movie.info["duration"])
    return frames, times


def _csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


_FFMPEG = next((str(f) for f in (ROOT / "vendor/imageio_ffmpeg/binaries").glob("ffmpeg*")
                if f.is_file() and f.suffix in ("", ".exe")), shutil.which("ffmpeg"))


class Animation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.ctx = Sandbox(self.base, {"ffmpeg": _FFMPEG} if _FFMPEG else {})
        self.counter = itertools.count()

    def invoke(self, name, **params):
        self.ctx.output = self.base / ("run%d" % next(self.counter))
        self.ctx.output.mkdir()
        op = "animation." + name
        result = animation.run(op, params, self.ctx)
        self.assertTrue(set(animation.SPECS[op]["outputs"]) <= set(result))
        json.dumps(result, allow_nan=False)
        return result

    def pic(self, name, color, size=(40, 22)):
        Image.new("RGBA", size, color).save(self.base / name)
        return name

    def test_specs_and_examples(self):
        for name, spec in animation.SPECS.items():
            self.assertTrue(name.startswith("animation."))
            self.assertTrue(set(spec["required"]) <= set(spec["example"]) <= set(spec["inputs"]))
            json.dumps(spec, ensure_ascii=False, allow_nan=False)
        result = self.invoke("motion", **animation.SPECS["animation.motion"]["example"])
        self.assertTrue(Path(result["preview"]).is_file())
        shutil.copyfile(result["animation"], self.base / "reel.webp")
        for name in ("sea", "sail01", "sail02", "shore", "sail", "key01", "key02", "key03"):
            self.pic(name + ".png", "#0D2345", (120, 80))
        scan = Image.new("RGB", (120, 80), "white")
        ImageDraw.Draw(scan).rectangle((22, 14, 99, 69), outline="black", width=3)
        scan.save(self.base / "drawing.png")
        for op, spec in animation.SPECS.items():
            if op == "animation.motion" or (op == "animation.to_video" and not _FFMPEG):
                continue
            with self.subTest(op=op):
                self.invoke(op.split(".")[-1], **spec["example"])

    def test_motion_sparse_animation_subrect_alpha_and_exact_timing(self):
        layer = {"kind": "ellipse", "width": 6, "height": 6, "fill": "#ff0000",
                 "x": 5, "y": 9, "keyframes": [
                     {"frame": 3, "opacity": 0.5, "ease": "hold"},
                     {"frame": 4, "x": 21, "fill": "#0000ff"},
                     {"frame": 6, "opacity": 0}]}
        result = self.invoke("motion", width=37, height=19, frame_count=24, fps=24,
                             layers=[layer], png_zip=True, supersample=1, loop=3)
        self.assertEqual(result["duration_ms"], 1000)
        images, times = _decode(result["animation"])
        self.assertEqual(len(images), 24)
        self.assertEqual(sum(times), 1000)
        self.assertEqual(times, [round((i+1)*1000/24)-round(i*1000/24) for i in range(24)])
        self.assertEqual(images[0].getpixel((5, 9)), (255, 0, 0, 255))
        self.assertEqual(images[2].getpixel((13, 9)), (128, 0, 128, 255))
        self.assertEqual(images[3].getpixel((17, 9))[3], 128)
        self.assertEqual(images[4].getpixel((5, 9))[3], 0)
        self.assertIsNone(images[6].getbbox())
        self.assertEqual(len(_csv(result["xsheet"])), 25)
        with Image.open(result["animation"]) as im:
            self.assertEqual(im.info["loop"], 3)
        with zipfile.ZipFile(result["frames_zip"]) as z:
            self.assertEqual(z.namelist(), [f"frame_{i:04d}.png" for i in range(24)])
            for path, frame in zip(z.namelist(), images):
                with Image.open(io.BytesIO(z.read(path))) as png:
                    self.assertIsNone(ImageChops.difference(png, frame).getbbox(alpha_only=False))

    def test_group_rotation_easing_visibility_and_image(self):
        blue = self.pic("蓝.png", "#0044ff", (6, 6))
        result = self.invoke("motion", width=64, height=40, frame_count=5, supersample=1,
                             layers=[{"kind": "group", "id": "pivot", "x": 20, "y": 20,
                                      "rotation": 90, "keyframes": [{"frame": 4, "x": 52, "ease": "ease_in"}]},
                                     {"kind": "image", "src": blue, "parent": "pivot", "x": 8, "end": 3},
                                     {"kind": "rect", "x": 6, "y": 10, "start": 3,
                                      "width": 6, "height": 8, "fill": "#aabbcc"}])
        frames, _ = _decode(result["animation"])
        self.assertEqual(frames[0].getpixel((20, 28)), (0, 68, 255, 255))
        self.assertEqual(frames[2].getpixel((28, 28)), (0, 68, 255, 255))
        self.assertEqual(frames[2].getpixel((36, 28))[3], 0)
        self.assertEqual(frames[3].getpixel((6, 10)), (170, 187, 204, 255))
        self.assertEqual(frames[3].getpixel((38, 28))[3], 0)

    def test_stroke_reveal_and_text(self):
        result = self.invoke("motion", width=192, height=108, frame_count=4,
                             layers=[{"kind": "bezier", "points": [[8, 9], [50, 13], [68, 8], [100, 15]],
                                      "reveal": 0, "stroke_width": 4, "keyframes": [{"frame": 3, "reveal": 1}]},
                                     {"kind": "text", "text": "蓝色 / BLUE", "font_size": 17,
                                      "x": 96, "y": 60, "rotation": -6, "start": 2}])
        frames, _ = _decode(result["animation"])
        self.assertIsNone(frames[0].getbbox())
        self.assertLess(frames[1].getbbox()[2], 75)
        self.assertGreater(frames[-1].getpixel((98, 15))[3], 160)
        self.assertIsNotNone(frames[2].crop((0, 30, 192, 90)).getbbox())

    def test_spline_loop_crosses_origin_without_stopping(self):
        # A four-sided path must continue horizontally across its top and bottom keys.
        positions = [(32, 8), (56, 32), (32, 56), (8, 32), (32, 8)]
        layer = {"kind": "rect", "width": 2, "height": 2,
                 "keyframes": [{"frame": 8*i, "x": x, "y": y, "ease": "spline"}
                               for i, (x, y) in enumerate(positions)]}
        result = self.invoke("motion", width=64, height=64, frame_count=32, supersample=1, layers=[layer])
        frames, _ = _decode(result["animation"])
        self.assertEqual(frames[0].getbbox(), (31, 7, 33, 9))
        self.assertEqual(frames[4].getbbox(), (46, 16, 48, 18))
        x1, y1, *_ = frames[1].getbbox()
        x2, y2, *_ = frames[-1].getbbox()
        self.assertEqual(x1-31, 31-x2)
        self.assertEqual(y1, y2)
        self.assertGreater(x1, 33)

    def test_alpha_deltas_preserve_rgb_changes_and_clear_odd_pixel(self):
        changing = []
        for i, color in enumerate(((200, 50, 75, 180), (0, 200, 30, 180), (0, 0, 0, 0))):
            im = Image.new("RGBA", (17, 13))
            im.putpixel((15, 11), color)
            im.save(self.base / f"s{i}.png")
            changing.append({"src": f"s{i}.png"})
        output = self.invoke("exposure", layers=[{"cels": changing}], fps=60)
        frames, times = _decode(output["animation"])
        self.assertEqual(sum(times), 50)
        for i, frame in enumerate(frames):
            with Image.open(self.base / f"s{i}.png") as original:
                self.assertEqual(frame.tobytes(), original.tobytes())

    def test_exposure_layers_holds_blanks_loop_and_csv(self):
        a = self.pic("=danger.png", "red")
        b = self.pic("b.png", "#00ff00", (8, 8))
        result = self.invoke("exposure", width=40, height=22, fps=12, frame_count=7,
                             layers=[{"name": "=1+1", "tail": "hold", "cels": [{"src": a}]},
                                     {"start": 1, "x": 6, "y": 5, "tail": "loop", "opacity": 0.5,
                                      "cels": [{"src": b, "hold": 2}, {"hold": 1}]}])
        frames, times = _decode(result["animation"])
        self.assertEqual([frame.getpixel((7, 6))[:2] for frame in frames],
                         [(255, 0), (127, 128), (127, 128), (255, 0), (127, 128), (127, 128), (255, 0)])
        self.assertEqual(sum(times), 583)
        self.assertEqual(frames[1].getpixel((5, 4)), (255, 0, 0, 255))
        sheet = _csv(result["xsheet"])
        self.assertEqual(len(sheet), 8)
        self.assertFalse(any(cell.startswith("=") for row in sheet for cell in row))
        self.assertIn("b.png", sheet[2][-1])
        self.assertEqual(sheet[4][-1], "")
        self.assertNotIn("frames_zip", result)

    def test_ink_extraction_fill_and_spill_safety(self):
        scan = Image.new("RGB", (41, 25), "white")
        d = ImageDraw.Draw(scan)
        d.rectangle((3, 3, 37, 21), outline="black", width=3)
        d.line((20, 4, 20, 21), fill="black", width=2)
        d.point((8, 6), fill="#808080")
        src = "scan.png"
        scan.save(self.base / src)
        result = self.invoke("ink", src=src, ink_color="#223344", black=0, paper=255,
                             fills=[{"x": 9, "y": 8, "color": "#ffc84a"},
                                    {"x": 25, "y": 8, "color": "#63cbe2"}])
        with Image.open(result["image"]) as colored:
            self.assertEqual(colored.getpixel((10, 10)), (255, 200, 74, 255))
            self.assertEqual(colored.getpixel((25, 10)), (99, 203, 226, 255))
            self.assertEqual(colored.getpixel((4, 5)), (34, 51, 68, 255))
            self.assertEqual(colored.getpixel((0, 0))[3], 0)
        with Image.open(result["lines"]) as lines:
            self.assertEqual(lines.getpixel((8, 6))[3], 127)
        for x in (0, 4):
            with self.assertRaises(ValueError):
                self.invoke("ink", src=src, fills=[{"x": x, "y": 7, "color": "#202020"}])
        with self.assertRaises(ValueError):
            self.invoke("ink", src=src, fills=[{"x": x, "y": 7, "color": "#202020"} for x in (9, 10)])
        with self.assertRaises(ValueError):
            self.invoke("ink", src=src, black=180, paper=120)

    def test_onion_ghost_order_luma_and_registration(self):
        for i in range(4):
            cell = Image.new("RGB", (30, 20), "white")
            ImageDraw.Draw(cell).line((5*i, 0, 5*i, 19), "black")
            cell.save(self.base / f"{i}.png")
        result = self.invoke("onion_skin", current="2.png", before=["1.png", "0.png"], after=["3.png"],
                             opacity=0.6, falloff=0.5, background="#00000000",
                             before_color="#ff0000", after_color="#0000ff")
        with Image.open(result["image"]) as view:
            self.assertEqual(view.getpixel((0, 2)), (255, 0, 0, 76))
            self.assertEqual(view.getpixel((5, 2)), (255, 0, 0, 153))
            self.assertEqual(view.getpixel((10, 2))[3], 255)
            self.assertEqual(view.getpixel((15, 2)), (0, 0, 255, 153))
            self.assertEqual(view.getpixel((20, 2))[3], 0)
        with self.assertRaises(ValueError):
            self.invoke("onion_skin", current="2.png", after=[self.pic("bad.png", "white")])
        with self.assertRaises(ValueError):
            self.invoke("onion_skin", current="2.png")

    def test_storyboard_cut_frames_and_letterboxing(self):
        a = self.pic("first.png", "red", (32, 32))
        b = self.pic("second.png", "blue", (48, 24))
        result = self.invoke("animatic", width=100, height=50, fps=24, title="试镜",
                             shots=[{"src": a, "hold": 2, "note": "升起"},
                                    {"src": b, "hold": 3, "note": "转身"}])
        shots = _read(result["cutlist"])["shots"]
        self.assertEqual([(s["start"], s["end"]) for s in shots], [(0, 2), (2, 5)])
        self.assertEqual(shots[0]["note"], "升起")
        self.assertEqual(result["frame_count"], 5)
        frames, times = _decode(result["animation"])
        self.assertEqual(sum(times), 208)
        self.assertEqual(frames[1].getpixel((50, 25))[:3], (255, 0, 0))
        self.assertEqual(frames[1].getpixel((0, 25))[:3], (0, 0, 0))
        self.assertEqual(frames[2].getpixel((0, 25))[:3], (0, 0, 255))
        with Image.open(result["board"]) as board:
            self.assertGreater(board.width, 600)

    def test_thin_shot_retains_a_visible_column(self):
        src = self.pic("slit.png", "red", (1, 512))
        result = self.invoke("animatic", width=32, height=32, shots=[{"src": src, "hold": 2}])
        with Image.open(result["preview"]) as image:
            self.assertEqual(image.getchannel("R").getbbox(), (15, 0, 16, 32))

    def test_breakdown_webp_roundtrip_and_variable_duration_gif(self):
        a, b = self.pic("a.png", "red"), self.pic("b.png", "#0077cc")
        movie = self.invoke("exposure", fps=24, layers=[{"cels": [{"src": a, "hold": 3},
                                                                  {"src": b, "hold": 2}, {"src": a}]}])
        output = self.invoke("breakdown", src=movie["animation"], fps=24)
        self.assertEqual([cel["hold"] for cel in output["cels"]], [3, 2, 1])
        self.assertEqual(output["frame_count"], 6)
        self.assertEqual(_read(output["report"])["seam_change"], 0)
        remake = self.invoke("exposure", fps=24, layers=[{"cels": output["cels"]}])
        self.assertEqual(_decode(movie["animation"]), _decode(remake["animation"]))
        first = Image.new("RGB", (31, 23), "red")
        first.save(self.base / "source.gif", save_all=True, append_images=[Image.new("RGB", first.size, "blue")],
                   duration=[50, 150], loop=0)
        output = self.invoke("breakdown", src="source.gif", fps=20)
        self.assertEqual([cel["hold"] for cel in output["cels"]], [1, 3])
        self.assertEqual(output["source_ms"], 200)

    def test_apng_cover_excluded_and_fractional_holds_quantized(self):
        cover = Image.new("RGBA", (25, 19), "black")
        pages = [Image.new("RGBA", cover.size, color) for color in ("red", "green", "blue")]
        cover.save(self.base / "anim.png", save_all=True, default_image=True,
                   append_images=pages, duration=[10, 190, 100])
        output = self.invoke("breakdown", src="anim.png", fps=10)
        self.assertEqual(output["dropped"], 1)
        self.assertEqual(output["source_ms"], 300)
        self.assertEqual([c["hold"] for c in output["cels"]], [2, 1])
        with Image.open(output["cels"][0]["src"]) as cel:
            self.assertEqual(cel.getpixel((10, 8)), (0, 128, 0, 255))

    def test_ink_exterior_and_alpha_mode(self):
        pic = Image.new("RGBA", (32, 17))
        ImageDraw.Draw(pic).rectangle((0, 4, 10, 15), "#0033aa")
        pic.save(self.base / "alpha.png")
        self.pic("blank.png", (0, 0, 0, 0), pic.size)
        exposed = self.invoke("ink", src="alpha.png", allow_open=True,
                              fills=[{"x": 30, "y": 15, "color": "#afeedd"}])
        self.assertEqual(exposed["regions"][0]["pixels"], 32*17-11*12)
        result = self.invoke("onion_skin", current="alpha.png", before=["blank.png"],
                             mode="alpha", background="#00000000")
        with Image.open(result["image"]) as view:
            self.assertEqual(view.tobytes(), pic.tobytes())

    @unittest.skipUnless(_FFMPEG, "Requires a configured FFmpeg")
    def test_video_bridge_preserves_frame_count_and_pads_odd_edges(self):
        movie = self.invoke("motion", width=37, height=21, frame_count=7, fps=12, layers=[
            {"kind": "rect", "x": 20, "y": 10, "width": 12, "height": 12, "fill": "#ff0000"}])
        result = self.invoke("to_video", src=movie["animation"], fps=12, matte="#0044ff")
        self.assertEqual((result["width"], result["height"], result["frame_count"]), (38, 22, 7))
        raw = subprocess.run([_FFMPEG, "-loglevel", "error", "-nostdin", "-i", result["video"],
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], check=True, capture_output=True,
                             timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        self.assertEqual(len(raw), 7*38*22*3)
        self.assertGreater(raw[2], 200)
        self.assertGreater(raw[(38*10+20)*3], 200)

    def test_invalid_inputs_bounded_and_local(self):
        self.pic("still.png", "purple")
        for bad in ({"kind": "group", "id": "cycle", "parent": "cycle"},
                    {"kind": "image", "src": "still.png", "fill": "#ffaa55"},
                    {"kind": "line", "points": [[0, 0], [50, 30]], "width": 7},
                    {"kind": "line", "points": [[-60000, 15], [60000, 23]], "scale": 8},
                    {"kind": "text", "text": "A", "keyframes": [{"frame": 3, "reveal": 0}]},
                    {"kind": "ellipse", "width": 2},
                    {"kind": "text"},
                    {"kind": "polygon", "points": [[2, 2], [4, 5]]},
                    {"kind": "bezier", "points": [[2, 2], [4, 5], [9, 5]]},
                    {"kind": "group", "keyframes": [{"frame": 2, "x": 5}, {"frame": 1, "x": 1}]},
                    {"kind": "group", "keyframes": [{"frame": 4, "x": 2}]},
                    {"kind": "image", "src": "https://example.invalid/a.png"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.invoke("motion", width=34, height=29, frame_count=3, layers=[bad])
        with self.assertRaises(ValueError):
            self.invoke("motion", width=4096, height=4096, frame_count=600, layers=[{"kind": "group"}])
        with self.assertRaises(ValueError):
            self.invoke("breakdown", src="still.png")
        with self.assertRaises(ValueError):
            self.invoke("exposure", layers=[{"cels": [{"src": "still.png", "hold": 400}]*2}])
        with self.assertRaises(ValueError):
            self.invoke("exposure", layers=[{"cels": [{"hold": 2}]}])
        with self.assertRaises(ValueError):
            self.invoke("ink", src="../escape.png")
        with self.assertRaises(ValueError):
            self.invoke("missing")


if __name__ == "__main__":
    unittest.main()
