"""All integration inputs are generated locally. No microphone or network."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

from tests.support import ROOT, Sandbox
from packs import speech

FFMPEG = next((ROOT / "vendor/imageio_ffmpeg/binaries").glob("ffmpeg-*.exe"), None)
ASSETS = ROOT / "resources/speech"
CAN_ASR = (os.name == "nt" and FFMPEG is not None
           and (ASSETS / "ggml-base-q5_1.bin").is_file()
           and (ASSETS / "win-x64/whisper-cli.exe").is_file())


class SpeechTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="配音 🎧 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ctx = Sandbox(self.root, {"ffmpeg": FFMPEG} if FFMPEG else {})

    def test_specs_and_examples(self):
        from aiwb.base import input_schema, validate
        for key, spec in speech.SPECS.items():
            with self.subTest(op=key):
                self.assertFalse(spec.get("network"))
                self.assertIn("os:win32", spec["requires"])
                validate(spec["example"], input_schema(spec))
        with self.assertRaises(ValueError):
            speech.run("speech.typo", {}, self.ctx)

    def test_cleanup_and_source_clock(self):
        data = {"transcription": [
            {"text": " [BLANK_AUDIO]", "offsets": {"from": 0, "to": 200}},
            {"text": " 第一行\n\n测试", "offsets": {"from": 300, "to": 1300}},
            {"text": " <i>Here & now</i>", "offsets": {"from": 1200, "to": 9000}},
        ]}
        cues = speech._cues(data, 3_600_000, 1800)
        self.assertEqual(cues, [
            {"start_ms": 3600300, "end_ms": 3601300, "text": "第一行 测试"},
            {"start_ms": 3601300, "end_ms": 3601800, "text": "<i>Here & now</i>"}
        ])
        result = speech._captions(self.ctx, cues)
        srt = Path(result["subtitle"]).read_text("utf-8")
        self.assertIn("01:00:00,300 --> 01:00:01,300", srt)
        self.assertNotIn("<i>", srt)
        vtt = Path(result["vtt"]).read_text("utf-8")
        self.assertTrue(vtt.startswith("WEBVTT\n\n"))
        self.assertIn("01:00:01.300 --> 01:00:01.800", vtt)
        self.assertIn("&lt;i&gt;Here &amp; now&lt;/i&gt;", vtt)
        self.assertEqual(json.loads(Path(result["segments"]).read_text("utf-8")), cues)
        self.assertIn("第一行 测试", Path(result["transcript"]).read_text("utf-8"))

    def test_rejects_nonmedia_and_unbounded_script_before_launch(self):
        (self.root / "input.m3u8").write_text("#EXTM3U", encoding="utf-8")
        with patch("subprocess.run") as proc:
            with self.assertRaises(ValueError):
                speech.run("speech.transcribe", {"src": "input.m3u8"}, self.ctx)
            for text in [" \r\n ", "a\x00b", "a\x01b", "x" * 2049, "line\n" * 201]:
                with self.assertRaises(ValueError):
                    speech.run("speech.synthesize", {"text": text}, self.ctx)
            proc.assert_not_called()

    def test_dub_rejects_conflicting_cues_before_launch(self):
        first = {"start_ms": 150, "end_ms": 3000, "text": "A new day."}
        with patch("subprocess.run") as proc:
            for cue in [dict(first, start_ms=2000, end_ms=4500),
                        dict(first, start_ms=3000, end_ms=3000),
                        dict(first, start_ms=3000, end_ms=3500, text=" ")]:
                with self.assertRaises(ValueError):
                    speech.run("speech.dub", {"cues": [first, cue]}, self.ctx)
            proc.assert_not_called()

    @unittest.skipUnless(os.name == "nt" and FFMPEG is not None, "Requires Windows SAPI and FFmpeg")
    def test_scheduled_voice_preserves_time_and_tempo(self):
        voices = speech.run("speech.voices", {}, self.ctx)["voices"]
        if not any(v["culture"].startswith("en-") for v in voices):
            self.skipTest("No English desktop voice")
        script = "The sun is rising over the city."
        pilot = speech.run("speech.synthesize", {"text": script, "language": "en"}, self.ctx)
        slot = int(pilot["duration_ms"] * .8)
        cues = [{"start_ms": 250, "end_ms": 250 + slot, "index": 1, "text": script},
                {"start_ms": 750 + slot, "end_ms": 4750 + slot, "index": 2, "text": "Day two."}]
        result = speech.run("speech.dub", {"cues": cues, "language": "en"}, self.ctx)
        self.assertEqual(set(result), set(speech.SPECS["speech.dub"]["outputs"]))
        self.assertEqual(result["duration_ms"], cues[-1]["end_ms"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["adjusted"], 1)
        with wave.open(result["audio"], "rb") as f:
            self.assertEqual(f.getnframes(), 24 * result["duration_ms"])
            self.assertFalse(any(f.readframes(250*24)))
            self.assertTrue(any(f.readframes(slot*24)))
            self.assertFalse(any(f.readframes(500*24)))
            self.assertTrue(any(f.readframes(4000*24)))
        short = [dict(cues[0], end_ms=350)]
        with self.assertRaisesRegex(ValueError, "第 1 条"):
            speech.run("speech.dub", {"cues": short, "language": "en"}, self.ctx)

    def test_lite_and_corrupt_assets_do_not_launch(self):
        with patch("subprocess.run") as proc:
            self.ctx.root = self.root
            (self.root / "clip.wav").write_bytes(b"RIFF")
            with self.assertRaisesRegex(RuntimeError, "资源"):
                speech.run("speech.transcribe", {"src": "clip.wav"}, self.ctx)
            resources = self.root / "resources/speech"
            (resources / "win-x64").mkdir(parents=True)
            for name in speech._FILES:
                (resources / name).write_bytes(b"invalid")
            with self.assertRaisesRegex(RuntimeError, "校验"):
                speech.run("speech.transcribe", {"src": "clip.wav"}, self.ctx)
            proc.assert_not_called()
        self.assertEqual(list(self.ctx.output.iterdir()), [])

    def test_long_audio_chunk_boundaries_preserve_source_samples(self):
        path = self.root / "long.wav"
        with wave.open(str(path), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            for i in range(605):
                block = bytes(32000) if i == 598 else b"\x64\x00" * 16000
                audio.writeframesraw(block)
        with wave.open(str(path), "rb") as audio:
            chunks = [(start, duration, len(data)) for start, duration, data in speech._chunks(audio)]
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0][1], chunks[1][0])
        self.assertTrue(598000 < chunks[1][0] < 599000)
        self.assertEqual(sum(row[1] for row in chunks), 605000)
        self.assertEqual(sum(row[2] for row in chunks), 605 * 32000)

    @unittest.skipUnless(os.name == "nt" and FFMPEG is not None, "Requires vendored FFmpeg")
    def test_second_audio_track_starts_after_video(self):
        movie = self.root / "两条音轨.mkv"
        subprocess.run([str(FFMPEG), "-hide_banner", "-nostdin", "-loglevel", "error",
                        "-f", "lavfi", "-i", "color=c=navy:s=64x64:r=10:d=2",
                        "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=2",
                        "-itsoffset", "1", "-f", "lavfi", "-i", "sine=f=220:r=16000:d=1",
                        "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "mpeg4",
                        "-c:a", "pcm_s16le", str(movie)],
                       check=True, timeout=25, creationflags=subprocess.CREATE_NO_WINDOW)
        decoded = speech._decode(self.ctx, movie, {"audio_track": 1, "start_ms": 250}, self.ctx.output)
        with wave.open(str(decoded), "rb") as audio:
            self.assertEqual(audio.getnframes(), 28_000)
            self.assertFalse(any(audio.readframes(11_950)))
            self.assertTrue(any(audio.readframes(10_000)))

    @unittest.skipUnless(os.name == "nt", "Requires Windows desktop SAPI")
    def test_narration_exact_multiline_subtitles(self):
        voices = speech.run("speech.voices", {}, self.ctx)["voices"]
        if not voices:
            self.skipTest("No Windows desktop voice installed")
        chosen = voices[0]["name"]
        result = speech.run("speech.synthesize", {
            "text": "早上好。 Good morning.\n\n<b>Day two</b> & rain.",
            "voice": chosen, "pause_ms": 325, "rate": 0, "volume": 85,
        }, self.ctx)
        self.assertEqual(result["voice"], chosen)
        self.assertEqual(result["language"], result["culture"].split("-")[0])
        self.assertEqual(set(speech.SPECS["speech.synthesize"]["outputs"]), set(result))
        self.assertEqual(result["count"], 2)
        rows = json.loads(Path(result["segments"]).read_text("utf-8"))
        self.assertEqual(rows[0]["start_ms"], 0)
        self.assertEqual(rows[1]["start_ms"] - rows[0]["end_ms"], 325)
        self.assertEqual(rows[1]["end_ms"], result["duration_ms"])
        self.assertEqual(rows[1]["text"], "<b>Day two</b> & rain.")
        with wave.open(result["audio"]) as f:
            self.assertEqual(f.getparams()[:3], (1, 2, 24000))
            self.assertTrue(any(f.readframes(f.getnframes())))
            self.assertEqual((f.getnframes()+12)//24, result["duration_ms"])
        self.assertEqual({p.name for p in self.ctx.output.iterdir()},
                         {"narration.wav", "captions.srt", "captions.vtt", "transcript.txt", "segments.json"})

    @unittest.skipUnless(os.name == "nt", "Requires Windows desktop SAPI")
    def test_missing_voice_never_substitutes_default(self):
        with self.assertRaisesRegex(ValueError, "语音"):
            speech.run("speech.synthesize", {"voice": "missing voice", "text": "One."}, self.ctx)
        self.assertEqual(list(self.ctx.output.iterdir()), [])

    @unittest.skipUnless(CAN_ASR, "Requires full local ASR resources and vendored FFmpeg")
    def test_silent_and_invalid_media(self):
        wavefile = self.root / "空白.wav"
        with wave.open(str(wavefile), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(64000))
        with self.assertRaisesRegex(ValueError, "静音|语音"):
            speech.run("speech.transcribe", {"src": wavefile.name}, self.ctx)
        wavefile.write_bytes(b"#EXTM3U\n")
        with self.assertRaisesRegex(ValueError, "音轨"):
            speech.run("speech.transcribe", {"src": wavefile.name}, self.ctx)
        self.assertEqual(list(self.ctx.output.iterdir()), [])

    @unittest.skipUnless(CAN_ASR, "Requires full local ASR resources and vendored FFmpeg")
    def test_real_asr_from_generated_audio_and_video(self):
        voices = speech.run("speech.voices", {}, self.ctx)["voices"]
        languages = {item["culture"].split("-")[0] for item in voices}
        cases = [
            ("en", "The sun is rising over the city. A new day begins.", ["sun", "city", "day"]),
            ("zh", "早上好，欢迎来到北京。今天天气很好。", ["早", "北京", "今天"]),
        ]
        if not languages.intersection({"en", "zh"}):
            self.skipTest("No Chinese or English desktop voice installed")
        for lang, script, keywords in cases:
            if lang not in languages:
                continue
            with self.subTest(language=lang):
                (self.root / lang).mkdir()
                tts = Sandbox(self.root / lang)
                voice = speech.run("speech.synthesize", {"text": script, "language": lang}, tts)
                src = voice["audio"]
                if lang == "en":
                    movie = self.root / "成片 1.mp4"
                    subprocess.run([str(FFMPEG), "-hide_banner", "-nostdin", "-loglevel", "error",
                                    "-f", "lavfi", "-i", "color=c=navy:s=128x96:r=10:d=10",
                                    "-i", src, "-c:v", "mpeg4", "-c:a", "aac", "-shortest", str(movie)],
                                   check=True, timeout=25, creationflags=subprocess.CREATE_NO_WINDOW)
                    src = str(movie)
                result = speech.run("speech.transcribe", {"src": src, "language": lang,
                                    "start_ms": 50, "duration_ms": 12000}, self.ctx)
                transcript = Path(result["transcript"]).read_text("utf-8").casefold()
                self.assertTrue(any(word in transcript for word in keywords), transcript)
                self.assertEqual(result["language"], lang)
                cues = json.loads(Path(result["segments"]).read_text("utf-8"))
                self.assertGreater(len(cues), 0)
                self.assertGreaterEqual(cues[0]["start_ms"], 50)
                self.assertLessEqual(cues[-1]["end_ms"], result["duration_ms"] + 50)
                self.assertEqual(set(speech.SPECS["speech.transcribe"]["outputs"]), set(result))
                self.assertFalse(any(x.is_dir() for x in self.ctx.output.iterdir()))


if __name__ == "__main__":
    unittest.main()
