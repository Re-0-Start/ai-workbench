"""Exercise the same local FFmpeg executable used by the launcher."""
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from packs import video


_ROOT = Path(__file__).resolve().parents[1]
_FFMPEG = next(
    (path for path in (_ROOT / "vendor/imageio_ffmpeg/binaries").glob("ffmpeg*")
     if path.is_file() and os.access(path, os.X_OK) and path.suffix in ("", ".exe")),
    shutil.which("ffmpeg"),
)


class _Context:
    def __init__(self, workspace):
        self.workspace = workspace
        self.output = Path(tempfile.mkdtemp(dir=workspace))
        self.root = _ROOT

    def file(self, name):
        path = (self.workspace / name).resolve()
        if not path.is_relative_to(self.workspace) or not path.is_file():
            raise ValueError("Input outside workspace or missing")
        return path

    def tool(self, name):
        assert name == "ffmpeg"
        return Path(_FFMPEG)

    def out(self, name):
        assert Path(name).name == name
        return self.output / name


def _ff(*args):
    return subprocess.run(
        [str(_FFMPEG), "-loglevel", "error", "-nostdin", "-threads", "2", *map(str, args)],
        check=True, capture_output=True, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


class VideoSafety(unittest.TestCase):
    def test_malformed_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            ctx = _Context(Path(temp))
            for name in ("playlist.m3u8", "disguised.mp4", "bad.mkv", "bad.avi", "input.mov"):
                (ctx.workspace / name).write_bytes(b"#EXTM3U\n#EXTINF:2,\nhttps://example.invalid/file\n")
                with self.subTest(name=name), self.assertRaises(ValueError):
                    video.run("video.inspect", {"src": name}, ctx)
            with self.assertRaises(ValueError):
                video.run("video.inspect", {"src": "https://example.invalid/input.mp4"}, ctx)

    def test_specs(self):
        json.dumps(video.SPECS, allow_nan=False)
        for name, spec in video.SPECS.items():
            self.assertTrue(name.startswith("video."))
            self.assertTrue(set(spec["required"]) <= set(spec["example"]) <= set(spec["inputs"]))
            self.assertEqual(spec["requires"], ["tool:ffmpeg"])


@unittest.skipUnless(_FFMPEG, "Requires a local FFmpeg build")
class VideoIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name).resolve()
        cls.red = "甲[red], 100%.mp4"
        cls.blue = "blue.mp4"
        cls.green = "green.mp4"
        _ff("-f", "lavfi", "-i", "color=c=red:s=160x90:r=24:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=2",
            "-metadata", "title=Untrusted text", "-c:v", "libx264", "-threads", "2",
            "-pix_fmt", "yuv420p", "-c:a", "aac", cls.base / cls.red)
        _ff("-f", "lavfi", "-i", "color=c=blue:s=96x96:r=30:d=1.5",
            "-c:v", "libx264", "-threads", "2", cls.base / cls.blue)
        _ff("-f", "lavfi", "-i",
            "color=c=lime:s=160x90:r=24:d=1,drawbox=x=40:y=20:w=80:h=50:color=blue:t=fill",
            "-c:v", "libx264", "-threads", "2", cls.base / cls.green)
        _ff("-f", "lavfi", "-i", "color=c=yellow:s=48x48:d=1",
            "-frames:v", "1", "-threads", "1", cls.base / "mark.png")
        _ff("-f", "lavfi", "-i", "sine=frequency=880:sample_rate=44100:duration=3",
            "-c:a", "pcm_s24le", cls.base / "music.wav")

    def invoke(self, name, **params):
        op = "video." + name
        result = video.run(op, params, _Context(self.base))
        json.dumps(result, allow_nan=False)
        self.assertTrue(set(video.SPECS[op]["outputs"]) <= set(result))
        for key in ("video", "image"):
            if key in result:
                self.assertGreater(Path(result[key]).stat().st_size, 100)
        return result

    def pixel(self, path, time=0, x=80, y=46):
        data = _ff("-ss", time, "-i", path, "-vf", f"format=rgb24,crop=1:1:{x}:{y}",
                   "-an", "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
        self.assertEqual(len(data), 3)
        return tuple(data)

    def rms(self, path, time):
        data = _ff("-ss", time, "-i", path, "-t", "0.1", "-vn", "-ac", "1",
                   "-ar", "8000", "-f", "s16le", "-")
        values = struct.unpack(f"<{len(data) // 2}h", data)
        self.assertGreater(len(values), 700)
        return math.sqrt(sum(value * value for value in values) / len(values))

    def test_inspect_and_trim(self):
        info = self.invoke("inspect", src=self.red)
        self.assertEqual((info["width"], info["height"], info["fps"]), (160, 90, 24))
        self.assertEqual((info["video_codec"], info["audio_codec"]), ("h264", "aac"))
        self.assertAlmostEqual(info["duration"], 2.0, delta=0.025)
        self.assertNotIn("Untrusted text", json.dumps(info))
        self.assertFalse(self.invoke("inspect", src=self.blue)["has_audio"])
        clip = self.invoke("trim", src=self.red, start=0.25, end=1.5)
        self.assertAlmostEqual(clip["duration"], 1.25, delta=0.05)
        self.assertGreater(self.rms(clip["video"], 1), 500)

    def test_clip_after_short_audio_track(self):
        short = self.base / "short_audio.mp4"
        _ff("-i", self.base / self.red, "-t", "0.5", "-i", self.base / self.red,
            "-map", "0:v", "-map", "1:a", "-c", "copy", short)
        for op in ("trim", "export"):
            with self.subTest(op=op):
                result = self.invoke(op, src=str(short), start=1.0)
                self.assertTrue(result["has_audio"])
                self.assertLess(self.rms(result["video"], 0.5), 30)

    def test_soundtrack_replace_untouched_video_and_exact_length(self):
        # The input's original audio lasts 2 s, but only 29 pictures are present.
        short = self.base / "short_picture.mp4"
        _ff("-t", "1.2", "-i", self.base / self.red, "-i", self.base / self.red,
            "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-threads", "1", "-c:a", "copy", short)
        result = self.invoke("soundtrack", src=str(short), audio="music.wav")
        self.assertTrue(result["has_audio"] and result["video_copied"])
        self.assertEqual(result["audio_codec"], "aac")
        self.assertAlmostEqual(result["duration"], 29 / 24, delta=0.006)
        self.assertAlmostEqual(result["video_duration"], 29 / 24, delta=0.00001)
        def digest(path):
            return _ff("-i", path, "-map", "0:v:0", "-c:v", "copy", "-f", "hash", "-")
        self.assertEqual(digest(short), digest(result["video"]))
        data = _ff("-i", result["video"], "-vn", "-ar", "8000", "-ac", "1", "-f", "s16le", "-")
        samples = struct.unpack(f"<{len(data)//2}h", data)
        self.assertAlmostEqual(len(samples) / 8000, 29 / 24, delta=0.022)
        crossings = sum(a <= 0 < b for a, b in zip(samples[100:8100], samples[101:8101]))
        self.assertAlmostEqual(crossings, 880, delta=3)

    def test_soundtrack_silent_animation_delay_trim_pad_and_fades(self):
        result = self.invoke("soundtrack", src=self.blue, audio="music.wav", delay=0.25,
                             audio_start=1, audio_end=1.8, fade_in=0.25, fade_out=0.25)
        self.assertAlmostEqual(result["duration"], 1.5, delta=0.006)
        path = result["video"]
        self.assertLess(self.rms(path, 0.05), 20)
        middle = self.rms(path, 0.6)
        self.assertGreater(middle, 500)
        for pos in (0.25, 0.95):
            self.assertLess(self.rms(path, pos), middle / 2)
        self.assertLess(self.rms(path, 1.3), 20)
        self.assertGreater(self.pixel(path, 1.4, x=40)[2], 220)

    def test_soundtrack_mix_and_invalid_inputs(self):
        result = self.invoke("soundtrack", src=self.red, audio="music.wav", mode="mix",
                             original_db=-6, delay=0.5)
        def level(when, hz):
            data = _ff("-ss", when, "-i", result["video"], "-t", "0.2", "-vn", "-ac", "1",
                       "-ar", "8000", "-f", "s16le", "-")
            samples = struct.unpack(f"<{len(data)//2}h", data)
            return abs(sum(s * complex(math.cos(2 * math.pi * hz * i / 8000),
                                       math.sin(2 * math.pi * hz * i / 8000))
                           for i, s in enumerate(samples))) / len(samples)
        self.assertGreater(level(0.1, 440), 250)
        self.assertLess(level(0.1, 880), 30)
        self.assertGreater(level(0.8, 440), 250)
        self.assertGreater(level(0.8, 880), 750)
        (self.base / "playlist.wav").write_bytes(b"#EXTM3U\nhttps://example.invalid/audio.wav")
        for invalid in ({"delay": 2.5}, {"audio_start": 3.1}, {"audio": "playlist.wav"},
                        {"gain_db": "3,anull"}, {"audio": "https://example.invalid/track.wav"},
                        {"fade_in": 1.25, "fade_out": 1.25}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.invoke("soundtrack", **{"src": self.red, "audio": "music.wav", **invalid})

    def test_soundtrack_animation_flow_with_duck_and_mix(self):
        from aiwb.engine import Runner
        from aiwb.state import Store
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Animation flow needs Pillow from the vendor directory")
        layers = [Image.new("RGB", (96, 64), color) for color in ("red", "blue")]
        layers[0].save(self.base / "reel.webp", save_all=True, append_images=layers[1:],
                       duration=500, loop=0, lossless=True)
        _ff("-f", "lavfi", "-i", "sine=frequency=300:duration=0.7", self.base / "voice.wav")
        flow = json.loads((_ROOT / "examples/video/animated_score.json").read_text(encoding="utf-8"))
        runner = Runner(self.base, store=Store(self.base / "history"))
        for method in ("sound.duck", "sound.mix"):
            with self.subTest(method=method):
                if method == "sound.mix":
                    flow["steps"][1] = {"id": "score", "op": method,
                                        "params": {"tracks": [{"src": "voice.wav"}, {"src": "music.wav"}]}}
                report = runner.flow(flow)
                master, verified = [row["result"] for row in report["steps"][-2:]]
                self.assertTrue(master["video_copied"] and verified["has_audio"])
                self.assertEqual((verified["fps"], verified["duration"]), (24, 1))
                self.assertGreater(self.rms(master["video"], 0.3), 100)
                self.assertGreater(self.pixel(master["video"], 0.8, x=40)[2], 220)

    def test_display_rotation_and_last_frame(self):
        rotated = self.base / "rotated.mp4"
        _ff("-i", self.base / self.red, "-c", "copy", "-metadata:s:v:0", "rotate=90", rotated)
        # New FFmpeg builds use the input display matrix option instead of the rotate tag.
        if self.invoke("inspect", src=str(rotated))["rotation"] == 0:
            _ff("-y", "-display_rotation", "90", "-i", self.base / self.red, "-c", "copy", rotated)
        info = self.invoke("inspect", src=str(rotated))
        self.assertEqual((info["display_width"], info["display_height"]), (90, 160))
        frame = self.invoke("frame", src=str(rotated), time=1.99)
        self.assertEqual((frame["width"], frame["height"]), (90, 160))

    def test_reframe_crop_rotate(self):
        result = self.invoke("reframe", src=self.red, width=120, height=120, mode="contain",
                             crop={"x": 0, "y": 0, "width": 120, "height": 60},
                             rotation=90, mirror=True)
        self.assertEqual((result["width"], result["height"]), (120, 120))
        self.assertLess(max(self.pixel(result["video"], x=8)), 20)
        self.assertGreater(self.pixel(result["video"], x=60)[0], 225)
        full = self.invoke("reframe", src=self.red, width=120, height=120, mode="cover")
        self.assertGreater(self.pixel(full["video"], x=8)[0], 225)

    def test_join_sync_with_silent_middle_and_different_sizes(self):
        clips = [{"src": self.red, "start": 0.25, "end": 1.25},
                 {"src": self.blue, "end": 1}, {"src": self.red, "start": 1}]
        result = self.invoke("join", clips=clips, fps=24, transition="fade", transition_duration=0.25)
        self.assertAlmostEqual(result["duration"], 2.5, delta=0.05)
        self.assertEqual([entry["start"] for entry in result["timeline"]], [0, 0.75, 1.5])
        self.assertGreater(self.pixel(result["video"], 0.5)[0], 220)
        self.assertGreater(self.pixel(result["video"], 1.2)[2], 220)
        self.assertGreater(self.pixel(result["video"], 2.25)[0], 220)
        mid = self.pixel(result["video"], 0.875)
        self.assertGreater(min(mid[0], mid[2]), 60)
        self.assertGreater(self.rms(result["video"], 0.25), 500)
        self.assertLess(self.rms(result["video"], 1.1), 30)
        self.assertGreater(self.rms(result["video"], 2.2), 500)

    def test_join_cut_and_scene_index(self):
        result = self.invoke("join", clips=[{"src": self.red, "end": 1}, {"src": self.blue}],
                             fps=30, mode="cover", mute=True)
        self.assertFalse(result["has_audio"])
        self.assertAlmostEqual(result["duration"], 2.5, delta=0.05)
        cues = self.invoke("scenes", src=result["video"], threshold=0.05)
        self.assertEqual(len(cues["cuts"]), 1)
        self.assertAlmostEqual(cues["cuts"][0]["time"], 1.0, delta=0.04)
        self.assertGreater(cues["cuts"][0]["score"], 0.05)

    def test_join_with_delayed_song_and_per_clip_speed(self):
        delayed = self.base / "delayed.mp4"
        _ff("-i", self.base / self.red, "-itsoffset", "0.5", "-i", self.base / self.red,
            "-map", "0:v", "-map", "1:a", "-t", "2", "-c", "copy", delayed)
        result = self.invoke("join", clips=[{"src": str(delayed), "factor": 2},
                                             {"src": self.blue, "end": 0.5, "factor": 0.5}], fps=24)
        self.assertAlmostEqual(result["duration"], 2, delta=0.04)
        self.assertEqual(result["timeline"][1]["start"], 1)
        self.assertLess(self.rms(result["video"], 0.025), 30)
        self.assertGreater(self.rms(result["video"], 0.45), 500)
        self.assertLess(self.rms(result["video"], 1.5), 30)

    def test_speed_and_pitch(self):
        for factor in (0.25, 4):
            with self.subTest(factor=factor):
                result = self.invoke("speed", src=self.red, factor=factor)
                self.assertAlmostEqual(result["duration"], 2 / factor, delta=0.05)
                raw = _ff("-i", result["video"], "-vn", "-ar", "8000", "-ac", "1", "-f", "s16le", "-")
                wave = struct.unpack(f"<{len(raw) // 2}h", raw)
                self.assertAlmostEqual(len(wave) / 8000, 2 / factor, delta=0.05)
                hz = sum(a <= 0 < b for a, b in zip(wave[300:3300], wave[301:3301])) * 8000 / 3000
                self.assertAlmostEqual(hz, 440, delta=10)

    def test_key_and_image_overlay(self):
        key = self.invoke("overlay", src=self.red, layer=self.green, scale=1, key="#00FF00",
                          similarity=0.2, blend=0.05, start=0.5, end=1.25)
        self.assertGreater(self.pixel(key["video"], 0.25)[0], 220)
        self.assertGreater(self.pixel(key["video"], 0.8)[2], 220)
        self.assertGreater(self.pixel(key["video"], 0.8, x=10)[0], 220)
        self.assertGreater(self.pixel(key["video"], 1.45)[0], 220)
        self.assertGreater(self.rms(key["video"], 1.65), 500)
        still = self.invoke("overlay", src=self.red, layer="mark.png", x=0, y=0, scale=0.25)
        self.assertGreater(self.pixel(still["video"], 1.5, x=12, y=12)[1], 210)

    def test_grade_and_stabilize(self):
        monochrome = self.invoke("grade", src=self.red, preset="mono")
        rgb = self.pixel(monochrome["video"])
        self.assertLess(max(rgb) - min(rgb), 5)
        stabilized = self.invoke("stabilize", src=self.green, method="deshake")
        self.assertAlmostEqual(stabilized["duration"], 1, delta=0.05)
        self.assertEqual(stabilized["method"], "deshake")
        auto = self.invoke("stabilize", src=self.red)
        self.assertIn(auto["method"], ("vidstab", "deshake"))
        self.assertEqual(list(Path(auto["video"]).parent.iterdir()), [Path(auto["video"])])
        self.assertGreater(self.rms(auto["video"], 1), 500)

    def test_export_profiles(self):
        for profile, codec, acodec in (("h264", "h264", "aac"), ("vp9", "vp9", "opus"),
                                       ("prores_hq", "prores", "pcm_s24le")):
            with self.subTest(profile=profile):
                result = self.invoke("export", src=self.red, profile=profile, fps=30)
                self.assertEqual((result["video_codec"], result["audio_codec"]), (codec, acodec))
                self.assertEqual(result["fps"], 30)
                self.assertAlmostEqual(result["duration"], 2, delta=0.05)

    def test_combined_export(self):
        result = self.invoke("export", src=self.red, start=0.25, end=1.75, fade_in=0.25,
                             fade_out=0.25, layout={"width": 120, "height": 120, "mode": "cover"},
                             grade={"preset": "mono"})
        self.assertEqual((result["width"], result["height"]), (120, 120))
        self.assertAlmostEqual(result["duration"], 1.5, delta=0.05)
        self.assertLess(max(self.pixel(result["video"], 0)), 15)
        mid = self.pixel(result["video"], 0.6)
        self.assertGreater(min(mid), 40)
        self.assertLess(max(mid) - min(mid), 5)
        self.assertLess(max(self.pixel(result["video"], 1.45)), 25)
        self.assertLess(self.rms(result["video"], 0), self.rms(result["video"], 0.6) / 2)
        self.assertLess(self.rms(result["video"], 1.4), self.rms(result["video"], 0.6) / 2)

    def test_restore_and_timed_mask(self):
        result = self.invoke("restore", src=self.green, denoise=2, sharpen=0.35, deinterlace=True)
        self.assertAlmostEqual(result["duration"], 1, delta=0.05)
        masked = self.invoke("mask", src=self.green, start=0.25, end=0.75,
                             region={"x": 60, "y": 24, "width": 40, "height": 42})
        self.assertGreater(self.pixel(masked["video"], 0.1)[2], 220)
        self.assertLess(max(self.pixel(masked["video"], 0.5)), 15)
        self.assertGreater(self.pixel(masked["video"], 0.5, x=12)[1], 220)
        self.assertGreater(self.pixel(masked["video"], 0.8)[2], 220)
        for mode in ("blur", "pixelate"):
            effect = self.invoke("mask", src=self.green, mode=mode, start=0.25, end=0.75,
                                 region={"x": 13, "y": 15, "width": 137, "height": 65})
            self.assertGreater(self.pixel(effect["video"], 0.5, x=39)[2], 60)
            self.assertLess(self.pixel(effect["video"], 0.1, x=39)[2], 60)

    def test_frame_and_contact_sheet(self):
        image = self.invoke("frame", src=self.red, time=1.5, width=192)
        self.assertEqual((image["width"], image["height"]), (192, 108))
        self.assertGreater(self.pixel(image["image"])[0], 220)
        sheet = self.invoke("contact_sheet", src=self.red, columns=3, rows=2, tile_width=128)
        self.assertEqual((sheet["width"], sheet["height"]), (384, 144))
        self.assertEqual(len(sheet["timestamps"]), 6)
        self.assertGreater(self.pixel(sheet["image"], x=355, y=112)[0], 220)
        last = self.invoke("contact_sheet", src=self.red, start=1.99, end=2, columns=2, rows=1, tile_width=96)
        self.assertGreater(self.pixel(last["image"], x=145, y=30)[0], 220)

    def test_bad_ranges_and_injection(self):
        for op, kwargs in [
            ("trim", {"src": self.red, "start": 1.5, "end": 1.25}),
            ("frame", {"src": self.red, "time": 99}),
            ("speed", {"src": self.red, "factor": float("nan")}),
            ("reframe", {"src": self.red, "width": 127, "height": 132}),
            ("reframe", {"src": self.red, "width": 96, "height": 96,
                         "crop": {"x": 45, "y": 10, "width": 120, "height": 48}}),
            ("grade", {"src": self.red, "brightness": "1,negate"}),
            ("overlay", {"src": self.red, "layer": "mark.png", "key": "#FFFF00,negate"}),
            ("join", {"clips": [{"src": self.red}, {"src": self.blue}], "transition": "fade",
                      "transition_duration": 1.8}),
            ("join", {"clips": [{"src": self.red}, {"src": self.blue}], "transition": "fade,negate"}),
        ]:
            with self.subTest(op=op, kwargs=kwargs), self.assertRaises(ValueError):
                self.invoke(op, **kwargs)
