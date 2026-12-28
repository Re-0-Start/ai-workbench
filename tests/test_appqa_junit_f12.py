"""JUnit-only regression cases for appqa.test_report."""
import json
from pathlib import Path
from tempfile import mkdtemp
from types import SimpleNamespace
import unittest

from aiwb import quality_signals
from packs import appqa


OP = "appqa.test_report"
CASE = "<testcase/>"
LEAF = '<testsuite tests="1">' + CASE + "</testsuite>"
PASS = ("pass", (), ())
REVIEW = ("review", ("incomplete",), ("test_incomplete",))
RUNNER = ("fail", ("runner_failed",), ("test_runner",))


class JUnitCounts(unittest.TestCase):
    def read_report(self, xml):
        root = Path(mkdtemp(prefix="appqa-junit-"))
        src, dst = root / "input.xml", root / "appqa.json"
        self.addCleanup(root.rmdir)
        self.addCleanup(src.unlink, missing_ok=True)
        self.addCleanup(dst.unlink, missing_ok=True)
        src.write_bytes(xml.encode("utf-8"))
        ctx = SimpleNamespace(file={src.name: src}.__getitem__, out={dst.name: dst}.__getitem__)
        result = appqa.run(OP, {"src": src.name}, ctx)
        self.assertEqual(result["report"], str(dst))
        self.assertEqual(result["format"], "junit")
        self.assertEqual(json.loads(dst.read_text(encoding="utf-8")),
                         {k: v for k, v in result.items() if k != "report"})
        return result

    def check_report(self, xml, rows, expected):
        result = self.read_report(xml)
        passed, failed, errors, skipped = rows
        counts = result["counts"]
        self.assertTrue(all(type(v) is int for v in counts.values()))
        self.assertEqual(counts, dict(passed=passed, failed=failed, errors=errors,
                                      skipped=skipped, total=sum(rows)))
        self.assertEqual([r["status"] for r in result["failures"]],
                         ["failed"] * failed + ["errors"] * errors)
        signals = quality_signals.assess(OP, result)
        verdict, findings, codes = expected
        self.assertEqual(result["verdict"], verdict)
        self.assertEqual(tuple(f["code"] for f in result["findings"]), findings)
        self.assertEqual(tuple(s["code"] for s in signals), codes)
        for signal in signals:
            warning = signal["code"] in {"test_incomplete", "tests_skipped", "no_tests"}
            self.assertEqual(signal["severity"], "warn" if warning else "fail")

    def test_suite_totals(self):
        bare = "<group>" + CASE + "</group>"
        full = "<group>" + LEAF + "</group>"
        for body, declared, total, expected in (
            (CASE + bare, 1, 2, REVIEW),
            (CASE + full, 1, 2, REVIEW),
            (CASE + "<testsuites>" + LEAF + "</testsuites>", 1, 2, REVIEW),
            (full, 0, 1, REVIEW),
            (CASE + full, 2, 2, REVIEW),
            (bare, 1, 1, REVIEW),
            (CASE + LEAF + full, 3, 3, PASS),
            (CASE + LEAF + full, 2, 3, REVIEW),
        ):
            with self.subTest(body=body, declared=declared):
                xml = f'<testsuites><testsuite tests="{declared}">{body}</testsuite></testsuites>'
                self.check_report(xml, (total, 0, 0, 0), expected)
        self.check_report(f"<testsuites><testsuite>{bare}</testsuite></testsuites>", (1, 0, 0, 0), PASS)

    def test_failure_counters(self):
        for field in ("errors", "failures"):
            for value, expected in (
                ("0", PASS), ("000000", PASS), ("00001", RUNNER), ("99999", RUNNER),
                ("100000", RUNNER), ("000001", RUNNER), ("0" * 4301 + "1", RUNNER),
                ("", REVIEW), ("-1", REVIEW), ("bad", REVIEW), ("+1", REVIEW),
            ):
                with self.subTest(field=field, value=value[:12], width=len(value)):
                    xml = f'<testsuite tests="1" {field}="{value}">{CASE}</testsuite>'
                    self.check_report(xml, (1, 0, 0, 0), expected)

    def test_failure_and_skip_signals(self):
        failed = "<testcase><failure/></testcase>"
        error = "<testcase><error/></testcase>"
        skip = "<testcase><skipped/></testcase>"
        both = ("fail", ("runner_failed", "incomplete"), ("test_runner", "test_incomplete"))
        for attrs in ('errors="1" failures="bad"', 'errors="bad" failures="1"'):
            with self.subTest(attrs=attrs):
                self.check_report(f"<testsuite {attrs}>{CASE}</testsuite>", (1, 0, 0, 0), both)
        hidden = f'<testsuites><testsuite tests="1">{CASE}<group>{failed}</group></testsuite></testsuites>'
        self.check_report(hidden, (1, 1, 0, 0),
                          ("fail", ("test_failures", "incomplete"), ("test_failures", "test_incomplete")))
        self.check_report(f'<testsuite failures="-1">{error}</testsuite>', (0, 0, 1, 0),
                          ("fail", ("test_failures", "incomplete"), ("test_errors", "test_incomplete")))
        self.check_report(f'<testsuite errors="100000">{failed}{error}{skip}</testsuite>', (0, 1, 1, 1),
                          ("fail", ("test_failures",), ("test_failures", "test_errors", "tests_skipped")))
        self.check_report(f"<testsuite>{CASE}{skip}</testsuite>", (1, 0, 0, 1),
                          ("pass", (), ("tests_skipped",)))
        self.check_report("<testsuite/>", (0, 0, 0, 0), ("review", ("no_tests",), ("no_tests",)))
        self.check_report(f"<testsuite>{skip}</testsuite>", (0, 0, 0, 1),
                          ("review", ("no_tests",), ("no_tests",)))

    def test_count_boundaries(self):
        for declared, actual, expected in (("00001", 1, PASS), ("000001", 1, REVIEW),
                                            ("50000", 50000, PASS), ("50001", 50000, REVIEW)):
            with self.subTest(declared=declared):
                self.check_report(f'<testsuite tests="{declared}">{CASE * actual}</testsuite>',
                                  (actual, 0, 0, 0), expected)
        with self.assertRaisesRegex(ValueError, "50000"):
            self.read_report("<testsuite>" + CASE * 50001 + "</testsuite>")
