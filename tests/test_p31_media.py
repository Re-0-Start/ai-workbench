"""Bounded, synthetic checks for media output, cue mixing and caption clipping."""
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import wave
import zlib

from tests.support import ROOT, Sandbox
from packs import post, sound, video


class MediaRegression(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctx = Sandbox(tmp.name)

    def _stub_video(self):
        (self.ctx.workspace / "input.mp4").write_bytes(b"\0\0\0\x18ftypisom" + bytes(12))
        mock = patch.object(video, "_probe", return_value={
            "display_width": 16, "display_height": 16, "duration": 1,
            "fps": 30000 / 1001, "has_audio": False,
        })
        mock.start()
        self.addCleanup(mock.stop)

    def test_frame_rejects_wrong_header_crc_dimensions_and_truncation(self):
        self._stub_video()

        def chunk(name, data):
            return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

        def png(width):
            header = chunk(b"IHDR", struct.pack(">IIBBBBB", width, 16, 8, 2, 0, 0, 0))
            pixels = zlib.compress(bytes(16 * (1 + 3 * width)))
            return b"\x89PNG\r\n\x1a\n" + header + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")

        def render(blob):
            def write(_ctx, args):
                Path(args[-1]).write_bytes(blob)
            with patch.object(video, "_call", side_effect=write) as call:
                try:
                    return video.run("video.frame", {"src": "input.mp4", "width": 16}, self.ctx)
                finally:
                    call.assert_called_once()

        image = png(16)
        for case, bad in (("24 bytes", image[:24]), ("signature", b"?" + image[1:]),
                          ("CRC", image[:32] + bytes([image[32] ^ 1]) + image[33:]),
                          ("no pixels", image[:33] + chunk(b"tEXt", b"k\0v") + image[-12:]),
                          ("empty data", image[:33] + chunk(b"IDAT", b"") + image[-12:]),
                          ("IDAT CRC", image[:41] + bytes([image[41] ^ 1]) + image[42:]),
                          ("trailing bytes", image + b"x"),
                          ("IEND", image[:-1]), ("dimensions", png(17))):
            with self.subTest(case=case):
                with self.assertRaises(ValueError):
                    render(bad)
                self.assertFalse(self.ctx.out("frame.png").exists())
        self.assertEqual(Path(render(image)["image"]).read_bytes(), image)

    def test_bundled_ffmpeg_frame_and_contact_sheet(self):
        binaries = ROOT / "vendor/imageio_ffmpeg/binaries"
        ffmpeg = next((p for p in binaries.glob("ffmpeg*") if p.is_file()
                       and p.suffix in ("", ".exe") and p.resolve().parent == binaries.resolve()), None)
        if not ffmpeg:
            self.skipTest("Bundled FFmpeg unavailable")
        self.ctx.tools["ffmpeg"] = ffmpeg
        src = self.ctx.workspace / "local.mp4"
        video._call(self.ctx, ["-f", "lavfi", "-i", "color=black:size=64x48:rate=25:duration=1",
                               "-c:v", "mpeg4", "-threads:v", "1", str(src)], timeout=30)
        frame = video.run("video.frame", {"src": src.name, "time": 0.2}, self.ctx)
        sheet = video.run("video.contact_sheet", {"src": src.name, "columns": 2, "rows": 1,
                                                  "tile_width": 48}, self.ctx)
        self.assertEqual(sheet["timestamps"], [0.25, 0.75])
        for result, size in ((frame, (64, 48)), (sheet, (96, 36))):
            data = Path(result["image"]).read_bytes()
            self.assertEqual((result["width"], result["height"]), size)
            self.assertEqual(struct.unpack(">II", data[16:24]), size)
            self.assertIn(b"IDAT", data)
            self.assertTrue(data.endswith(b"IEND\xaeB\x60\x82"))

    def _mix(self, cues, frames):
        folder = Path(tempfile.mkdtemp(dir=self.ctx.workspace))
        result = sound.run("sound.cues", {"fps": "25", "length_frames": frames,
                                           "cues": cues}, Sandbox(folder))
        sheet = json.loads(Path(result["sheet"]).read_text(encoding="utf-8"))
        with wave.open(result["audio"], "rb") as audio:
            self.assertEqual((audio.getnchannels(), audio.getsampwidth(), audio.getframerate()), (1, 2, 48000))
            self.assertEqual(audio.getnframes(), frames * 1920)
            pcm = audio.readframes(audio.getnframes())
        self.assertEqual(sheet["samples"] * 2, len(pcm))
        self.assertEqual(result["count"], len(cues))
        return pcm, sheet

    def test_overlapping_disjoint_and_cross_second_cues_preserve_waveform(self):
        cues = [{"frame": frame, "hz": 500 + i * 50, "gain_db": -3, "length_ms": 100}
                for i, frame in enumerate((16, 9, 1, 0, 0))]
        original, base = self._mix(cues, 100)
        shifted, later = self._mix([{**c, "frame": c["frame"] + 24} for c in cues], 100)
        delay = 24 * 1920 * 2
        self.assertEqual(shifted, bytes(delay) + original[:-delay])
        self.assertEqual([c["sample"] for c in later["cues"]], [f * 1920 for f in (24, 24, 25, 33, 40)])
        self.assertEqual(base["mix_gain_db"], later["mix_gain_db"])
        self.assertLess(base["mix_gain_db"], -3)
        for frame in (0, 1, 9, 16):
            self.assertTrue(any(original[frame * 3840:(frame + 1) * 3840]))
        self.assertFalse(any(original[4 * 3840:9 * 3840]))
        self.assertFalse(any(shifted[43 * 3840:]))

    def test_sparse_cue_and_clipped_final_block(self):
        with patch.object(sound, "round", wraps=round, create=True) as rounded:
            pcm, sheet = self._mix([{"frame": 12, "length_ms": 4}], 25)
        self.assertLess(rounded.call_count, 256)  # 192 PCM samples plus timing and gain
        self.assertEqual(sheet["cues"][0]["samples"], 192)
        start = 12 * 3840
        self.assertFalse(any(pcm[:start]))
        self.assertTrue(any(pcm[start:start + 384]))
        self.assertFalse(any(pcm[start + 384:]))
        pcm, sheet = self._mix([{"frame": 26, "length_ms": 500}], 27)
        self.assertEqual(sheet["cues"][0]["samples"], 1920)
        self.assertFalse(any(pcm[:-3840]))
        self.assertTrue(any(pcm[-3840:]))

    def test_timeline_fractional_boundaries_with_repeated_unsorted_subtitles(self):
        self._stub_video()
        lines = [(134, 180, "after"), (90, 200, "<i>wide</i>"), (66, 68, "left"),
                 (0, 66, "before"), (133, 135, "right")]
        source = self.ctx.workspace / "source.srt"
        source.write_text("".join(f"{i}\n00:00:00,{a:03} --> 00:00:00,{b:03}\n{text}\n\n"
                                  for i, (a, b, text) in enumerate(lines, 1)), encoding="utf-8")
        clip = {"src": "input.mp4", "start": 0.067, "end": 0.133, "subtitle": source.name}
        out = post.run("post.timeline", {"clips": [clip, clip]}, self.ctx)
        self.assertEqual((out["frames"], out["fps"], out["cue_count"]), (4, "30000/1001", 5))
        page = post.run("post.subtitle_read", {"src": out["subtitle"]}, self.ctx)
        # [2, 4) at 30000/1001 fps is [66.733..., 133.466...) ms. The final
        # sliver in the second occurrence rounds to zero and must be omitted.
        self.assertEqual([(c["start_ms"], c["end_ms"], c["text"]) for c in page["cues"]],
                         [(0, 1, "left"), (23, 67, "wide"), (66, 67, "right"),
                          (67, 68, "left"), (90, 133, "wide")])
