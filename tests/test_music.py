"""Offline tests for generated music, film spotting, sound design and SMF I/O."""
import json
import math
import struct
import tempfile
import unittest
import wave
from fractions import Fraction
from pathlib import Path

from tests.support import Sandbox
from aiwb.base import input_schema, validate
from packs import music

import numpy as np


def _wav(path):
    with wave.open(str(path), "rb") as src:
        assert (src.getframerate(), src.getnchannels(), src.getsampwidth()) == (48000, 2, 3)
        data = src.readframes(src.getnframes())
        assert len(data) == 6 * src.getnframes()
    a = np.frombuffer(data, np.uint8).reshape((-1, 2, 3)).astype(np.int32)
    return ((a[:, :, 2] << 24) | (a[:, :, 1] << 16) | (a[:, :, 0] << 8)) >> 8


def _midi(*tracks, division=96):
    header = struct.pack(">4sIHHH", b"MThd", 6, int(len(tracks) > 1), len(tracks), division)
    return header + b"".join(struct.pack(">4sI", b"MTrk", len(t)) + t for t in tracks)


def _json(path):
    return json.loads(Path(path).read_text("utf-8"))


class MusicTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="music ")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        self.calls = 0

    def call(self, operation, **params):
        self.calls += 1
        ctx = Sandbox(self.folder)
        ctx.output = self.folder / str(self.calls)
        ctx.output.mkdir()
        op = "music." + operation
        result = music.run(op, params, ctx)
        self.assertTrue(set(music.SPECS[op]["outputs"]) <= set(result))
        json.dumps(result, allow_nan=False)
        return result

    def test_contract(self):
        for name, spec in music.SPECS.items():
            with self.subTest(name=name):
                json.dumps(spec, ensure_ascii=False, allow_nan=False)
                validate(spec["example"], input_schema(spec))
                self.assertFalse(spec.get("network"))

    def test_film_sync_stem_null_and_midi(self):
        out = self.call("score", length_frames=96, fps="24000/1001", hits=[2, 51],
                        seed=14, stems=True, chords=["Dm9", "Bbmaj7"])
        a = _wav(out["audio"])
        self.assertEqual(len(a), 192192)
        self.assertEqual(out["samples"], len(a))
        self.assertAlmostEqual(out["duration_s"], 4.004)
        self.assertAlmostEqual(out["bpm"], 480 / 4.004, places=4)
        self.assertGreater(np.max(abs(a)), 3000000)
        self.assertLessEqual(np.max(abs(a)), 8388608 * 10 ** (-3 / 20) + 1)
        self.assertGreater(np.std(a[:, 1] - a[:, 0]), 30000)
        self.assertTrue((a[[0, -1]] == 0).all())
        self.assertEqual(set(out["stems"]), {"keys", "strings", "bass", "motif", "drums"})
        subtotal = sum(_wav(path) for path in out["stems"].values())
        self.assertLessEqual(np.max(abs(subtotal - a)), 4)
        chart = _json(out["sheet"])
        self.assertEqual([row["sample"] for row in chart["hits"]], [4004, 102102])
        self.assertEqual([row["chord"] for row in chart["bars"]], ["Dm9", "Bbmaj7"])
        for hit in chart["hits"]:
            self.assertTrue(any(e["part"] == "drums" and e["sample"] == hit["sample"]
                                for e in chart["notes"]))
        info = self.call("inspect", src=out["midi"])
        self.assertEqual(info["format"], 1)
        self.assertEqual(len(info["tracks"]), 6)
        self.assertEqual(info["note_count"], len(chart["notes"]))
        self.assertLess(abs(info["duration_s"] - out["duration_s"]), .0006)
        self.assertEqual(info["unpaired"], 0)
        self.assertEqual(info["meters"][0]["numerator"], 4)
        self.assertEqual(info["meters"][0]["denominator"], 4)

    def test_voice_leading_loops_variation_and_fixed_tempo(self):
        params = dict(form="loop", style="pulse", key="Bb", mode="major", bpm=150,
                      chords=["Bb", "Gm7", "Ebmaj7", "Fsus4"], duration_s=6.4, seed=6)
        a = self.call("score", **params)
        b = self.call("score", **params, stems=True)
        self.assertEqual(Path(a["audio"]).read_bytes(), Path(b["audio"]).read_bytes())
        self.assertEqual(Path(a["midi"]).read_bytes(), Path(b["midi"]).read_bytes())
        pcm = _wav(a["audio"])
        self.assertLess(np.max(abs(pcm[0] - pcm[-1])), .04 * 8388608)
        self.assertGreater(np.std(pcm[-2000:]), 50000)
        bars = _json(a["sheet"])["bars"]
        for before, after in zip(bars, bars[1:]):
            self.assertLessEqual(max(abs(i-j) for i, j in zip(before["voicing"], after["voicing"])), 6)
        c = self.call("score", form="underscore", style="suspense", duration_s=2.25, bpm=93)
        self.assertEqual(c["bpm"], 93)
        self.assertEqual(c["samples"], 108000)
        self.assertNotIn("motif", {n["part"] for n in _json(c["sheet"])["notes"]})
        d = self.call("score", **dict(params, seed=7))
        self.assertNotEqual(Path(a["midi"]).read_bytes(), Path(d["midi"]).read_bytes())

    def test_sequence_pitch_quantization_and_render(self):
        events = [{"part": "keys", "beat": 0, "beats": 1, "pitch": 69, "velocity": 97},
                  {"part": "bass", "beat": 1.5, "beats": .5, "pitch": 33}]
        out = self.call("sequence", bpm=120, duration_s=1.2, events=events, space=0)
        a = _wav(out["audio"])
        spectrum = np.abs(np.fft.rfft(a[:24000, 0] * np.hanning(24000)))
        self.assertLessEqual(abs(int(np.argmax(spectrum)) * 2 - 440), 2)
        info = self.call("inspect", src=out["midi"])
        self.assertEqual(info["note_count"], 2)
        notes = _json(info["report"])["notes"]
        self.assertEqual([x["pitch"] for x in notes], [69, 33])
        self.assertEqual([x["velocity"] for x in notes], [97, 84])
        self.assertEqual(notes[1]["time_s"], .75)
        self.assertEqual(notes[1]["duration_s"], .25)
        rendered = self.call("render_midi", src=out["midi"], space=0, stems=True)
        self.assertEqual(rendered["samples"], 57600)
        self.assertEqual(set(rendered["stems"]), {"bass", "keys"})
        self.assertTrue(np.array_equal(a, _wav(rendered["audio"])))

    def test_type_zero_running_status_overlap_and_tempo_map(self):
        # At tick 96 the tempo drops from 120 to 60. Running Note On with
        # zero velocity closes the oldest overlapping note of that pitch.
        track = bytes.fromhex("00 C0 30 00 90 3C 60 30 3C 40 30 3C 00 "
                              "00 FF 51 03 0F 42 40 60 80 3C 20 00 FF 2F 00")
        src = self.folder / "timing.mid"
        src.write_bytes(_midi(track))
        parsed = self.call("inspect", src=src.name)
        self.assertEqual(parsed["duration_s"], 1.5)
        self.assertEqual([t["bpm"] for t in parsed["tempos"]], [120, 60])
        notes = _json(parsed["report"])["notes"]
        self.assertEqual([n["duration_s"] for n in notes], [.5, 1.25])
        rendered = self.call("render_midi", src=src.name, stems=True)
        self.assertEqual(set(rendered["stems"]), {"strings"})
        self.assertEqual(len(_wav(rendered["audio"])), 72000)
        self.assertGreater(np.std(_wav(rendered["audio"])[50000:60000]), 100000)

    def test_sfx_spotting_and_gain(self):
        fps = "30000/1001"
        events = [{"frame": 10, "sound": "click", "pan": -1, "duration_s": .08},
                  {"frame": 20, "sound": "confirm", "pan": 1},
                  {"frame": 40, "sound": "whoosh", "duration_s": .9, "pan_end": -.3}]
        out = self.call("sfx", fps=fps, length_frames=53, events=events)
        a = _wav(out["audio"])
        point = lambda i: round(i * 48000 / Fraction(fps))
        self.assertEqual(len(a), point(53))
        rows = _json(out["sheet"])["events"]
        self.assertEqual([r["sample"] for r in rows], [point(10), point(20), point(40)])
        self.assertTrue(rows[-1]["trimmed"])
        self.assertFalse(a[:point(10)].any())
        self.assertFalse(a[point(10):point(20), 1].any())
        self.assertFalse(a[point(20):point(40), 0].any())
        self.assertGreater(np.max(abs(a[point(10):point(20), 0])), 400000)
        self.assertFalse(a[-1].any())
        one = {"frame": 0, "sound": "knock", "duration_s": .12}
        x = self.call("sfx", events=[one])
        y = self.call("sfx", events=[dict(one, gain_db=-6)])
        self.assertAlmostEqual(np.max(abs(_wav(y["audio"]))) / np.max(abs(_wav(x["audio"]))),
                               10**(-6/20), places=5)
        z = self.call("sfx", events=[dict(one, gain_db=6)] * 6, peak_dbfs=-5)
        self.assertLessEqual(np.max(abs(_wav(z["audio"]))), 8388608 * 10**(-5/20) + 1)

    def test_all_sounds_are_active_and_finite(self):
        kinds = music.SPECS["music.sfx"]["inputs"]["events"]["items"]["properties"]["sound"]["enum"]
        events = [{"frame": i*12, "sound": k, "duration_s": .4} for i, k in enumerate(kinds)]
        a = _wav(self.call("sfx", fps="24", events=events)["audio"])
        for i, k in enumerate(kinds):
            with self.subTest(sound=k):
                clip = a[i*24000:i*24000+19200]
                self.assertGreater(np.std(clip), 4000)
                self.assertLess(np.max(abs(clip)), 8388607)
                self.assertTrue((clip[[0, -1]] == 0).all())

    def test_wav_tempo_key_and_picture_grid(self):
        for tonic, third, name, mode, bpm, rate in [(60, 3, "C", "minor", 120, 44100),
                                                    (62, 4, "D", "major", 96, 48000)]:
            n = round(60/bpm*rate)
            t = np.arange(n)/rate
            chord = sum(a*np.sin(2*np.pi*(440 * 2**((tonic+s-69)/12))*t)
                        for a, s in [(1., 0), (.65, third), (.6, 7)])
            signal = np.tile(chord*np.exp(-t*7)*12000, 14)
            path = self.folder / (name + ".wav")
            with wave.open(str(path), "wb") as w:
                w.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                w.writeframes(signal.astype("<i2").tobytes())
            obj = self.call("analyze", src=path.name, fps="24")
            self.assertAlmostEqual(obj["bpm"], bpm, delta=.6)
            self.assertEqual(obj["key_candidates"][0]["key"], name)
            self.assertEqual(obj["key_candidates"][0]["mode"], mode)
            rows = _json(obj["report"])["beats"]
            self.assertTrue(13 <= len(rows) <= 15)
            self.assertEqual(rows[1]["frame"] - rows[0]["frame"], round(24*60/bpm))
            self.assertLess(abs(rows[1]["sample"] - rows[0]["sample"] - n), .005*rate)

    def test_silence_no_guess_and_truncated_wav(self):
        path = self.folder / "blank.wav"
        with wave.open(str(path), "wb") as w:
            w.setparams((2, 3, 48000, 0, "NONE", "not compressed"))
            w.writeframes(bytes(2*3*48000*4))
        result = self.call("analyze", src=path.name)
        self.assertIsNone(result["bpm"])
        self.assertEqual(result["key_candidates"], [])
        self.assertEqual(result["beat_count"], 0)
        path.write_bytes(path.read_bytes()[:512])
        with self.assertRaises(ValueError):
            self.call("analyze", src=path.name)

    def test_title_audio_estimates_avoid_out_of_band_subdivisions(self):
        out = self.call("score", seed=27, style="cinematic", chords=["Dmadd9", "Bbmaj7", "Gm9", "Dmadd9"],
                        energy=.72, hits=[180], length_frames=240, fps="24")
        analysis = self.call("analyze", src=out["audio"])
        self.assertAlmostEqual(analysis["bpm"], out["bpm"], delta=1)
        self.assertEqual(analysis["key_candidates"][0]["key"], "D")
        self.assertEqual(analysis["key_candidates"][0]["mode"], "minor")
        beats = _json(analysis["report"])["beats"]
        self.assertLessEqual(beats[0]["frame"], 1)
        self.assertLessEqual(abs(beats[12]["frame"] - 180), 1)

    def test_published_score_timing_and_midi(self):
        examples = Path(__file__).resolve().parents[1] / "examples" / "music"
        params = _json(examples / "title.json")
        self.assertEqual(params, _json(examples / "title.flow.json")["steps"][0]["params"])
        self.assertEqual(params["hits"], [180])
        original = (examples / "title.mid").read_bytes()
        (self.folder / "title.mid").write_bytes(original)
        info = self.call("inspect", src="title.mid")
        self.assertEqual((info["note_count"], info["unpaired"], info["duration_s"]), (66, 0, 10))
        markers = _json(info["report"])["markers"]
        self.assertTrue(any(m["text"] == "Hit frame 180" and m["time_s"] == 7.5 for m in markers))

    def test_reject_ambiguous_unsafe_and_oversized_work(self):
        for op, params in [
            ("score", {"bpm": 0}), ("score", {"hits": [96], "length_frames": 96}),
            ("score", {"chords": ["H13"]}), ("score", {"duration_s": 121}),
            ("score", {"form": "loop", "bpm": 90, "duration_s": 3}),
            ("score", {"duration_s": 3, "length_frames": 75}),
            ("score", {"energy": math.nan}), ("score", {"output": "../bad.wav"}),
            ("sfx", {"events": [{"frame": 9, "sound": "click"}], "length_frames": 9}),
            ("sfx", {"events": [{"frame": 0, "sound": "rain", "duration_s": 10}] * 50}),
            ("sequence", {"events": [{"part": "keys", "beat": 0, "beats": 1, "pitch": 130}]}),
            ("sequence", {"events": [{"part": "strings", "beat": 0, "beats": 1, "pitch": 60}]*2}),
        ]:
            with self.subTest(op=op, params=str(params)[:80]), self.assertRaises(ValueError):
                self.call(op, **params)

    def test_reject_malformed_smf(self):
        for raw in [
            b"not SMF", _midi(b"\0\xff\x2f\0", division=0xE728), _midi(b"\0\x40\x40"),
            _midi(bytes.fromhex("00 FF 51 03 00 00 00 00 FF 2F 00")),
            _midi(bytes.fromhex("81 81 81 81 00 FF 2F 00")), _midi(b"\0\x90\x20"),
            _midi(b"\0\xff\x01\x7f"), _midi(b"\0\x90\xff\0\0\xff\x2f\0"),
            _midi(b"\0\x90\x40\x40"), _midi(b"\0\xff\x2f\0")[:-1],
        ]:
            path = self.folder / "bad.mid"
            path.write_bytes(raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.call("inspect", src=path.name)


if __name__ == "__main__":
    unittest.main()
