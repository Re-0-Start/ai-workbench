"""Local data-only regressions for log classification and voice PCM handling."""
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import wave

from packs import defense, speech
from tests.support import Sandbox


class LogAndPcmChecks(unittest.TestCase):
    def test_plain_log_skips_impossible_status_patterns(self):
        with patch.object(defense, "_ACCESS_STATUS") as access, patch.object(defense, "_STATUS_FIELD") as field:
            self.assertEqual(defense._log_codes("INFO " + "word " * 1700), ("info", None))
            access.search.assert_not_called()
            field.search.assert_not_called()

    def test_access_status_precedes_path_and_does_not_expose_text(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            lines = [
                'INFO "GET /error?status=501 HTTP/1.1" 201 4',
                'INFO status_code: 504',
                'WARN http_status=403',
                'ERROR masked fixture',
                '{"severity":"warn","status":202}',
                'INFO ' + 'q'*8192 + ' status=500',
            ]
            source = root / "data.log"
            source.write_text("\n".join(lines), encoding="utf8")
            result = defense.run("defense.logs", {"src": source.name}, Sandbox(root))
            raw = Path(result["report"]).read_text("utf8")
            doc = json.loads(raw)
            self.assertEqual(doc["attention_lines"], [2, 3, 4])
            self.assertEqual((doc["http"]["2xx"], doc["http"]["4xx"], doc["http"]["5xx"]), (2, 1, 1))
            self.assertNotIn("masked fixture", raw)
            self.assertNotIn("status=501", raw)

    def test_voice_segment_complete_or_rejected(self):
        pcm = b"\x12\x00" * 24001
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "voice.wav"
            with wave.open(str(path), "wb") as src:
                src.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                src.writeframes(pcm)
            good = path.read_bytes()
            odd = bytearray(good[:-1])
            struct.pack_into("<I", odd, 4, len(odd) - 8)
            struct.pack_into("<I", odd, 40, len(pcm) - 1)
            for label, payload in (("complete", good), ("short", good[:-2]), ("odd", odd)):
                path.write_bytes(payload)
                result = io.BytesIO()
                with self.subTest(label=label), wave.open(result, "wb") as dst:
                    dst.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                    if label == "complete":
                        speech._append_wave(dst, path)
                        self.assertEqual(dst.tell(), 24001)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "PCM"):
                            speech._append_wave(dst, path)
            path.write_bytes(good)
            stream = io.BytesIO()
            with wave.open(stream, "wb") as dst:
                dst.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                speech._append_wave(dst, path)
            with wave.open(io.BytesIO(stream.getvalue()), "rb") as check:
                self.assertEqual(check.readframes(24001), pcm)
