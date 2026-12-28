"""Offline tests of the public quality assessment contract."""
import json
import tempfile
import unittest
from pathlib import Path

from tests.support import Sandbox
from packs import appqa, game, prompt, search


class QualitySignals(unittest.TestCase):
    def setUp(self):
        from aiwb import quality_signals

        self.assess = quality_signals.assess
        self.info = quality_signals.signal_info

    def check(self, op, result, *expected):
        signals = self.assess(op, result)
        self.assertEqual([(row["code"], row["severity"]) for row in signals], list(expected))
        for row in signals:
            self.assertEqual(set(row), {"code", "severity", "reason", "advice"})
            self.assertRegex(row["code"], r"^[a-z]+(?:_[a-z]+)*$")
            self.assertLessEqual(len(row["code"]), 48)
            for key in ("reason", "advice"):
                self.assertRegex(row[key], r"[\u4e00-\u9fff]")
                self.assertLessEqual(len(row[key]), 80)
            self.assertEqual(self.info(row["code"]), row)

    def test_valid_response_can_be_blocked_even_when_the_checker_succeeds(self):
        with tempfile.TemporaryDirectory() as folder:
            ctx = Sandbox(Path(folder))
            reply = dict(status="blocked", result="待处理", artifacts=[], evidence=[], limits=["缺数据"])
            result = prompt.run("prompt.check", {"kind": "response", "text": json.dumps(reply)}, ctx)
            self.assertTrue(result["ok"])
            self.check("prompt.check", result, ("reply_blocked", "fail"))
            reply.update(status="done", limits=[])
            result = prompt.run("prompt.check", {"kind": "response", "text": json.dumps(reply)}, ctx)
            self.assertFalse(result["ok"])
            self.check("prompt.check", result, ("reply_no_evidence", "fail"))
            reply.update(evidence=["已复核"])
            result = prompt.run("prompt.check", {"kind": "response", "text": json.dumps(reply)}, ctx)
            self.check("prompt.check", result)

    def test_report_counts_distinguish_failure_error_skipped_and_no_execution(self):
        with tempfile.TemporaryDirectory() as folder:
            ctx = Sandbox(Path(folder))
            report = Path(folder) / "cases.xml"

            def read(cases):
                report.write_text(f"<testsuite>{cases}</testsuite>", encoding="utf8")
                return appqa.run("appqa.test_report", {"src": report.name}, ctx)

            skipped = "<testcase><skipped/></testcase>"
            result = read('<testcase name="private"><failure/></testcase><testcase><error/></testcase>' + skipped)
            self.assertEqual(result["verdict"], "fail")
            self.check("appqa.test_report", result, ("test_failures", "fail"),
                       ("test_errors", "fail"), ("tests_skipped", "warn"))
            self.check("appqa.test_report", read(skipped), ("no_tests", "warn"))
            self.check("appqa.test_report", read("<testcase/>" + skipped), ("tests_skipped", "warn"))
            self.check("appqa.test_report", read("<testcase/>"))

    def test_unsolvable_level_and_bad_replay_are_distinct(self):
        with tempfile.TemporaryDirectory() as folder:
            ctx = Sandbox(Path(folder))
            level = Path(folder) / "level.json"
            for row, moves, expected in (
                ("S#E", "", [("level_unreachable", "fail")]),
                ("S..E", "", [("level_over_budget", "fail")]),
                ("S.E", "RL", [("replay_lost", "fail")]),
                ("S.E", "R", []),
                ("S.E#.", "RR", []),
            ):
                with self.subTest(row=row, moves=moves):
                    level.write_text(json.dumps({"rows": [row], "budget": 2}), encoding="utf8")
                    result = game.run("game.level_check", {"level": level.name, "moves": moves}, ctx)
                    self.check("game.level_check", result, *expected)

    def test_local_search_without_a_match_does_not_report_source_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            ctx = Sandbox(Path(folder))
            (Path(folder) / "input.txt").write_text("lilac blooms", encoding="utf8")
            params = {"query": "parsley", "files": ["input.txt"]}
            result = search.run("search.local", params, ctx)
            self.assertEqual(result["status"], "empty")
            self.check("search.local", result, ("search_empty", "info"))
            params["query"] = "lilac"
            self.check("search.local", search.run("search.local", params, ctx))

    def test_validation_failures_and_partial_results(self):
        for op, result, code, severity in [
            ("nativeqa.replay", {"verdict": "fail", "executed": False}, "snapshot_assertion", "fail"),
            ("nativeqa.audit", {"verdict": "review"}, "interface_review", "warn"),
            ("appqa.apk", {"verdict": "fail", "signature_verified": False}, "apk_signature", "fail"),
            ("appqa.android_manifest", {"verdict": "fail"}, "package_failed", "fail"),
            ("appqa.ipa", {"verdict": "review"}, "package_review", "warn"),
            ("appqa.msix", {"verdict": "fail", "block_map_valid": False}, "package_blocks", "fail"),
            ("appqa.visual_diff", {"verdict": "fail"}, "visual_regression", "fail"),
            ("appqa.flutter_test", {"verdict": "fail", "exit_code": 1}, "test_runner", "fail"),
            ("appqa.test_report", {"verdict": "fail"}, "test_report_failed", "fail"),
            ("appqa.test_report", {"verdict": "review", "findings": [{"code": "incomplete"}]},
             "test_incomplete", "warn"),
            ("webqa.browser", {"passed": False, "errors": 2}, "web_check", "fail"),
            ("webqa.static", {"passed": True, "warnings": 1}, "web_review", "warn"),
            ("quality.ruff_check", {"clean": False}, "lint_findings", "warn"),
            ("search.github", {"status": "partial", "count": 1}, "search_partial", "warn"),
            ("search.news", {"status": "error", "count": 0}, "search_failed", "fail"),
            ("comfy.validate", {"valid": False, "rendered": False}, "graph_invalid", "fail"),
            ("data.validate", {"valid": False}, "data_invalid", "fail"),
            ("defense.checksum", {"matched": False}, "checksum_mismatch", "fail"),
            ("defense.sarif", {"passed": False, "incomplete": True}, "sarif_incomplete", "fail"),
            ("defense.sarif", {"passed": False, "triggered": 2}, "sarif_triggered", "fail"),
            ("defense.policy", {"passed": False, "failures": 1}, "policy_failed", "fail"),
            ("defense.policy", {"passed": True, "skipped": 1}, "policy_skipped", "warn"),
            ("defense.sbom_diff", {"baseline_skipped": 1}, "inventory_skipped", "warn"),
            ("defense.licenses", {"unknown": 1}, "license_review", "warn"),
            ("defense.logs", {"malformed": 1}, "log_malformed", "warn"),
            ("prompt.check", {"ok": False}, "prompt_invalid", "fail"),
            ("prompt.check", {"ok": True, "declared_status": "partial"}, "reply_partial", "warn"),
            ("prompt.check", {"ok": True, "review": {"ratings": [1, 2, 2]}}, "manual_review", "warn"),
            ("prompt.compose", {"fallback": True}, "generic_profile", "info"),
            ("prompt.compare", {"context": {"truncated": True}}, "context_truncated", "warn"),
        ]:
            with self.subTest(op=op, code=code):
                self.check(op, result, (code, severity))

    def test_browser_errors_take_precedence_without_losing_warnings(self):
        failure = ("web_check", "fail")
        warning = ("web_review", "warn")
        for flags in ({}, {"passed": True}, {"passed": False}, {"passed": None}):
            with self.subTest(flags=flags):
                self.check("webqa.browser", {**flags, "errors": 2, "warnings": 0}, failure)
                self.check("webqa.browser", {**flags, "errors": 2, "warnings": 1}, failure, warning)
        self.check("webqa.browser", {"errors": 1}, failure)
        self.check("webqa.browser", {"passed": False, "errors": 0}, failure)

        files = {"report": "report.json", "summary": "summary.html", "screenshots": ["view.png"]}
        self.check("webqa.browser", dict(files, passed=True, errors=0, warnings=0))
        self.check("webqa.browser", dict(files, passed=True, errors=0, warnings=1), warning)
        self.check("webqa.browser", dict(files, passed=False, errors=1, warnings=1), failure, warning)

    def test_browser_counts_require_positive_integers_and_stay_scoped(self):
        for value in (0, -1, None, False, True, "2", 1.0, [], {}):
            with self.subTest(value=value):
                self.check("webqa.browser", {"errors": value, "warnings": value})
        self.check("webqa.browser", {"errors": "2", "warnings": 1}, ("web_review", "warn"))
        self.check("webqa.browser", {"errors": True, "warnings": 1}, ("web_review", "warn"))
        self.check("webqa.browser", {"errors": 1, "warnings": True}, ("web_check", "fail"))
        self.check("webqa.static", {"errors": 2, "warnings": 1}, ("web_review", "warn"))
        self.check("custom.action", {"errors": 2, "warnings": 1})

    def test_browser_evidence_follows_quality_when_passed_is_true(self):
        from aiwb import learning, measurement

        op = "webqa.browser"
        files = {"report": "report.json", "summary": "summary.html", "screenshots": ["view.png"]}
        failure = ("web_check", "fail")
        warning = ("web_review", "warn")
        for errors, warnings, expected, status, verdict in (
            (1, 1, [failure, warning], "fail", "failed"),
            (1, 0, [failure], "fail", "failed"),
            (0, 1, [warning], "warn", "review"),
            (0, 0, [], "no_signal", "checked"),
        ):
            with self.subTest(errors=errors, warnings=warnings):
                result = dict(files, passed=True, errors=errors, warnings=warnings)
                signals = self.assess(op, result)
                self.assertIs(result["passed"], True)
                self.assertEqual([(row["code"], row["severity"]) for row in signals], expected)
                review = {"signals": signals, "status": learning.level(signals)}
                self.assertEqual(review["status"], status)
                self.assertEqual(measurement.evidence(op, result, review), verdict)

    def test_media_document_and_project_limitations(self):
        for op, result, code, severity in [
            ("sound.dialogue", {"within_target": False}, "audio_target", "fail"),
            ("speech.dub", {"adjusted": 1}, "dub_sped_up", "info"),
            ("speech.voices", {"count": 0}, "voices_empty", "warn"),
            ("post.subtitle_qc", {"passed": False}, "subtitle_check", "fail"),
            ("post.subtitle_retime", {"dropped": 2, "clipped": 3}, "subtitle_trimmed", "info"),
            ("music.inspect", {"unpaired": 2}, "midi_unpaired", "warn"),
            ("animation.to_video", {"dropped": 1}, "frames_dropped", "warn"),
            ("video.scenes", {"truncated": True}, "scenes_truncated", "warn"),
            ("ocr.image", {"word_count": 0, "confidence": 0}, "ocr_empty", "warn"),
            ("ocr.searchable_pdf", {"word_count": 2, "confidence": 69.9}, "ocr_review", "warn"),
            ("barcode.decode", {"count": 0}, "barcode_empty", "info"),
            ("excel.extract", {"truncated": True}, "sheet_truncated", "warn"),
            ("pdf.extract", {"pages_without_text": [1]}, "pdf_no_text", "warn"),
            ("word.extract", {"paragraphs": 0, "tables": 0}, "word_empty", "info"),
            ("office.fill", {"missing": ["private"]}, "template_missing", "warn"),
            ("office.fill", {"unused": ["private"]}, "template_unused", "info"),
            ("table.report", {"missing": 5}, "report_missing", "info"),
            ("table.join", {"matched_left": 0, "left_only": 2, "right_only": 3}, "join_empty", "warn"),
            ("font.coverage", {"missing": [{"character": "私"}]}, "font_missing", "warn"),
            ("css.palette", {"parse_errors": 1}, "css_partial", "warn"),
            ("cad.dxf_inspect", {"geometry_complete": False}, "dxf_partial", "warn"),
            ("cad.stl_inspect", {"closed_oriented": False}, "mesh_invalid", "warn"),
            ("cam.gcode_lint", {"complete": False}, "path_partial", "warn"),
            ("cam.path_report", {"outside_indices": [0]}, "path_outside", "warn"),
            ("design.contrast", {"passes": 1, "pairs": [{}, {}]}, "contrast_below_target", "warn"),
            ("design.icon_set", {"upscaled": True}, "icon_enlarged", "info"),
            ("design.recolor", {"unmatched": ["#111111"]}, "recolor_unmatched", "warn"),
            ("diagram.mindmap", {"quality": {"label_overlaps": 2}}, "diagram_overlap", "warn"),
            ("diagram.analyze", {"cannot_finish": ["private"]}, "diagram_dead_end", "warn"),
            ("game.godot_level", {"solvable": False}, "level_unsolvable", "fail"),
        ]:
            with self.subTest(op=op, code=code):
                self.check(op, result, (code, severity))

    def test_thresholds_and_multiple_reasons_do_not_duplicate_failure(self):
        self.check("sound.normalize", {"within_target": False, "checks": {
            "loudness": False, "peak": False, "lra": False, "private": False,
        }}, ("audio_loudness", "fail"), ("audio_peak", "fail"), ("audio_range", "fail"))
        self.check("post.subtitle_qc", {"passed": False, "counts": {"speed": 2, "overlap": 1}},
                   ("subtitle_timing", "fail"), ("subtitle_readability", "fail"))
        self.check("quality.python_imports", {"errors": [{}], "unresolved_count": 3, "cycles": [["a"]]},
                   ("imports_partial", "warn"), ("imports_unresolved", "warn"), ("import_cycles", "info"))
        self.check("text.match", {"matched": 1, "results": [{"tied": True}, {"tied": False}]},
                   ("match_tie", "warn"), ("match_missing", "info"))
        self.check("diagram.flowchart", {"quality": {"route_node_hits": 3, "label_overlaps": 1},
                                         "analysis": {"unreachable": ["private"]}},
                   ("diagram_unreachable", "warn"), ("diagram_overlap", "warn"))
        self.check("data.validate", {"valid": False, "truncated": True},
                   ("data_invalid", "fail"), ("validation_truncated", "info"))

    def test_intentional_omissions_counters_and_unrelated_outputs_do_not_trigger(self):
        for op, result in [
            ("custom.action", {"passed": False, "valid": False, "error": "private", "count": 0}),
            ("search.index", {"status": "empty", "count": 0}),
            ("comfy.compare", {"equal": False, "rendered": False}),
            ("qr.qrcode", {"error": "M", "verified": True}),
            ("nativeqa.harness", {"verdict": "generated", "executed": False}),
            ("androidlab.prepare", {"verdict": "prepared", "executed": False}),
            ("nativeqa.replay", {"verdict": "pass", "executed": False}),
            ("webqa.static", {"passed": True, "warnings": 0}),
            ("prompt.check", {"ok": True, "declared_status": "done", "review": {"ratings": [2, 2, 2]}}),
            ("quality.ruff_format", {"changed": True}),
            ("text.match", {"matched": 2, "results": [{"tied": False}, {"tied": False}]}),
            ("design.contrast", {"passes": 2, "pairs": [{}, {}]}),
            ("ocr.image", {"word_count": 1, "confidence": 70}),
            ("word.extract", {"paragraphs": 0, "tables": 1}),
            ("pdf.extract", {"pages": 1, "total_pages": 10, "pages_without_text": []}),
            ("table.join", {"matched_left": 1, "left_only": 1, "right_only": 3}),
            ("diagram.analyze", {"cycle_groups": [["a", "b"]], "topological_order": []}),
            ("sound.normalize", {"within_target": True, "checks": {"lra": True}, "mode": "dynamic"}),
            ("defense.checksum", {"matched": 0}),
            ("data.validate", {"valid": "false"}),
            ("defense.policy", {"skipped": True}),
            ("appqa.test_report", {"counts": [], "findings": [None, {"code": []}]}),
            ("prompt.check", {"review": {"ratings": [False]}, "issues": None}),
            ("sound.dialogue", {"checks": "private"}),
            ("diagram.flowchart", {"quality": ["private"], "analysis": None}),
        ]:
            with self.subTest(op=op):
                self.check(op, result)

    def test_only_allowlisted_codes_can_be_persisted_and_lookups_are_fresh(self):
        private = "private-15291"
        result = {"query": private, "status": "error", "message": private, "report": private,
                  "sources": [{"status": "error", "code": code, "message": private} for code in
                              (private, "timeout", "timeout", "rate_limited", "invalid_query", "denied",
                               "invalid_response", "dependency", "oversize", "tls", "unavailable")]}
        raw = json.dumps(result)
        signals = self.assess("search.web", result)
        self.assertEqual(len(signals), 6)
        self.assertEqual(signals[0]["severity"], "fail")
        self.assertIn("search_timeout", [s["code"] for s in signals])
        self.assertEqual(len(set(s["code"] for s in signals)), 6)
        self.assertNotIn(private, json.dumps(signals))
        self.assertEqual(json.dumps(result), raw)
        self.assertEqual(signals, self.assess("search.web", result))
        signals[0]["reason"] = private
        self.info("search_failed")["advice"] = private
        self.assertNotIn(private, json.dumps(self.info("search_failed")))
        self.assertEqual(self.info(private), {})
        self.assertEqual(self.info([]), {})
        self.assertEqual(self.assess("search.web", None), [])
        self.assertEqual(self.assess([], result), [])


    def test_skipped_checks_and_signing_limits_do_not_claim_a_bad_signature(self):
        self.check("defense.policy", {"successes": 0, "warnings": 0, "failures": 0,
                                      "skipped": 2, "passed": False},
                   ("policy_no_checks", "fail"), ("policy_skipped", "warn"))
        self.check("defense.policy", {"successes": 1, "warnings": 2, "failures": 0, "passed": True},
                   ("policy_warning", "warn"))
        self.check("defense.sarif", {"passed": False}, ("sarif_failed", "fail"))
        self.check("defense.logs", {"attention": 1}, ("log_review", "info"))
        self.check("appqa.test_report", {"verdict": "review"}, ("test_review", "warn"))
        for op, code in (("appqa.ipa", "ios_signing"), ("appqa.msix", "windows_signing")):
            result = {"verdict": "review", "findings": [{"code": code}]}
            self.check(op, result, ("signing_unverified", "info"))
            result["findings"].append({"code": "minimum_os"})
            self.check(op, result, ("package_review", "warn"))
            result["verdict"] = "fail"
            self.check(op, result, ("package_failed", "fail"))

    def test_missing_material_and_thresholds_have_specific_advice(self):
        self.check("prompt.check", {"ok": False, "issues": ["missing_limits"], "declared_status": "partial"},
                   ("reply_no_limits", "fail"), ("reply_partial", "warn"))
        self.check("prompt.check", {"ok": False, "issues": ["possible_secret", "private"]},
                   ("prompt_sensitive", "fail"))
        self.check("prompt.compare", {"variants": [{"fallback": True}, {"fallback": True}]},
                   ("generic_profile", "info"))
        self.check("html.text", {"characters": 0}, ("html_empty", "info"))
        self.check("sound.analyze", {"integrated_lufs": None}, ("loudness_unmeasured", "info"))
        self.check("sound.analyze", {"integrated_lufs": -18.4, "truncated": True})
        self.check("diagram.flowchart", {"quality": {"crossings": 3}}, ("diagram_crossings", "info"))
        self.check("search.web", {"status": "partial", "count": 0,
                                  "sources": [{"status": "error", "code": "redirect"}]},
                   ("search_partial", "warn"), ("search_redirect", "warn"), ("search_empty", "info"))

    def test_unknown_result_shapes_are_harmless_for_all_registered_operations(self):
        from aiwb.catalog import registry

        for op, (spec, _) in registry()[0].items():
            with self.subTest(op=op):
                self.check(op, {})
                self.check(op, {field: "arbitrary-text" for field in spec["outputs"]})
