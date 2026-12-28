"""Offline checks against synthetic artifacts. Nothing in the fixtures is executed."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from packs import defense
from tests.support import Sandbox


class DefenseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctx = Sandbox(Path(tmp.name))

    def file(self, name, body):
        path = self.ctx.workspace / name
        if isinstance(body, bytes):
            path.write_bytes(body)
        else:
            path.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
        return name

    def operation(self, name, src, **params):
        op = "defense." + name
        arguments = {"src": src, **params}
        with patch("socket.socket", side_effect=AssertionError("network")), \
             patch("subprocess.Popen", side_effect=AssertionError("process")):
            result = defense.run(op, arguments, self.ctx)
        json.dumps(result, allow_nan=False)
        self.assertTrue(set(defense.SPECS[op]["outputs"]) <= result.keys())
        return result

    def saved(self, result, key="report"):
        path = Path(result[key])
        self.assertEqual(path.parent, self.ctx.output)
        return json.loads(path.read_text(encoding="utf-8"))

    def test_all_catalog_examples_and_documented_counts(self):
        samples = Path(__file__).resolve().parents[1] / "examples" / "defense"
        for sample in samples.rglob("*"):
            if sample.is_file():
                local = self.ctx.workspace / sample.relative_to(samples)
                local.parent.mkdir(parents=True, exist_ok=True)
                local.write_bytes(sample.read_bytes())
        expected = {
            "sbom": {"components": 3, "skipped": 0},
            "sbom_diff": {"added": 1, "removed": 1, "changed": 1, "unchanged": 1},
            "licenses": {"matched": 1, "unknown": 1, "review": 1},
            "binary_info": {"bytes": 64, "format": "ELF"},
            "checksum": {"matched": True, "bytes": 3},
            "sarif": {"triggered": 1, "passed": False, "total": 3},
            "policy": {"warnings": 1, "successes": 3, "passed": False},
            "logs": {"attention": 2, "lines": 4},
        }
        for op, spec in defense.SPECS.items():
            name = op.split(".")[1]
            with self.subTest(op=op):
                self.assertFalse(spec["requires"])
                self.assertTrue(set(spec["required"]) <= spec["example"].keys() <= spec["inputs"].keys())
                result = self.operation(name, **spec["example"])
                self.assertEqual({k: result[k] for k in expected[name]}, expected[name])

    def npm(self):
        return self.file("package-lock.json", {
            "lockfileVersion": 3, "packages": {
                "": {"name": "app", "version": "1.0.0"},
                "node_modules/@demo/word": {
                    "version": "2.1.0", "license": "MIT",
                    "resolved": "https://example.invalid/private-sample"},
                "node_modules/word/node_modules/@demo/word": {"version": "2.1.0"},
                "node_modules/a": {"version": "1.0.0", "license": "(MIT OR Apache-2.0)"},
                "node_modules/b": {"version": "1.0.0"},
                "node_modules/c": {"link": True, "resolved": "private-sample"},
                "node_modules/d": {"version": "git+https://example.invalid/private-sample"},
            }})

    def test_sbom_npm_scope_duplicates_and_unresolved(self):
        result = self.operation("sbom", self.npm())
        self.assertEqual((result["components"], result["duplicates"], result["skipped"]), (3, 1, 2))
        bom = self.saved(result, "sbom")
        self.assertEqual((bom["bomFormat"], bom["specVersion"]), ("CycloneDX", "1.6"))
        self.assertNotIn("private-sample", json.dumps([bom, result]))
        self.assertEqual({c["purl"] for c in bom["components"]},
                         {"pkg:npm/%40demo/word@2.1.0", "pkg:npm/a@1.0.0", "pkg:npm/b@1.0.0"})
        first = Path(result["sbom"]).read_bytes()
        self.assertEqual(first, Path(self.operation("sbom", self.npm())["sbom"]).read_bytes())

    def test_sbom_npm_v1_nested_dependencies(self):
        src = self.file("npm-shrinkwrap.json", {"lockfileVersion": 1, "dependencies": {
            "x": {"version": "1.2", "dependencies": {"x": {"version": "1.1"}}}}})
        self.assertEqual(self.operation("sbom", src)["components"], 2)

    def test_python_pins_only_no_following_includes_or_expanding_markers(self):
        text = ("\ufeff# Example\nFoo_Bar[io]==1.0+local ; python_version > '3'\n"
                "foo.bar==1.0+local  # repeat\nsecond==2.0 \\\n"
                "  --hash=sha256:" + "a" * 64 + "\n"
                "next>=3\n-r ../../private-sample.txt\nthing @ https://example.invalid\npart==2.*\n")
        result = self.operation("sbom", self.file("requirements-dev.txt", text))
        self.assertEqual((result["components"], result["duplicates"], result["skipped"]), (2, 1, 4))
        bom = self.saved(result, "sbom")
        self.assertIn("pkg:pypi/foo-bar@1.0%2Blocal", json.dumps(bom))
        self.assertNotIn("private-sample", json.dumps(bom))

    def test_toml_and_pipfile_sources(self):
        for name, body, purl in (
            ("uv.lock", 'version=1\n[[package]]\nname="foo"\nversion="1.0"\n', "pkg:pypi/foo@1.0"),
            ("poetry.lock", '[[package]]\nname="foo"\nversion="1.0"\n', "pkg:pypi/foo@1.0"),
            ("pylock.toml", 'lock-version="1.0"\n[[packages]]\nname="foo"\nversion="1.0"\n',
             "pkg:pypi/foo@1.0"),
            ("Cargo.lock", 'version=4\n[[package]]\nname="bar"\nversion="1.2.3"\n', "pkg:cargo/bar@1.2.3"),
            ("Pipfile.lock", {"default": {"Foo": {"version": "==1.0"}}, "develop": {}},
             "pkg:pypi/foo@1.0"),
        ):
            with self.subTest(name=name):
                result = self.operation("sbom", self.file(name, body))
                self.assertEqual(self.saved(result, "sbom")["components"][0]["purl"], purl)

    def test_license_policy_uses_exact_declarations_and_unknown_bucket(self):
        bom = self.operation("sbom", self.npm())["sbom"]
        result = self.operation("licenses", bom, allowed=["MIT"])
        self.assertEqual((result["matched"], result["unknown"], result["review"]), (1, 1, 1))
        self.assertEqual(len(self.saved(result)["components"]), 3)
        src = self.file("package.json", {"name": "desk", "version": "1.1.0", "license": "Apache-2.0"})
        result = self.operation("licenses", src)
        self.assertEqual(result["declared"], 1)
        self.assertEqual(self.saved(result)["components"][0]["licenses"], ["Apache-2.0"])

    def test_licenses_in_project_manifests_with_dynamic_versions(self):
        manifests = {"pyproject.toml": '[project]\nname="Example-App"\ndynamic=["version"]\nlicense="MIT"\n',
                     "Cargo.toml": '[package]\nname="bar"\nlicense="MIT"\nversion="1.0"\n',
                     "package.json": {"name": "demo", "license": "MIT"}}
        for name, doc in manifests.items():
            with self.subTest(name=name):
                report = self.operation("licenses", self.file(name, doc), allowed=["MIT"])
                self.assertEqual(report["matched"], 1)
                self.assertEqual(self.saved(report)["components"][0]["version"], "1.0" if name == "Cargo.toml" else None)

    def test_cyclonedx_nested_components_and_license_expressions(self):
        src = self.file("components.cdx.json", {"bomFormat": "CycloneDX", "specVersion": "1.5",
            "components": [{"name": "base", "version": "1", "licenses": [{"license": {"id": "MIT"}}],
                            "components": [{"name": "demo", "group": "org.example", "version": "1.2.0",
                                            "licenses": [{"expression": "MIT OR ISC"}]}]}]})
        result = self.operation("licenses", src, allowed=["MIT"])
        self.assertEqual((result["components"], result["matched"], result["review"]), (2, 1, 1))
        inventory = self.operation("sbom", src)
        self.assertEqual(self.operation("sbom_diff", inventory["sbom"], baseline=src)["unchanged"], 2)

    def test_untrusted_declarations_excluded_and_conflicts_flagged(self):
        src = self.file("package-lock.json", {"lockfileVersion": 2, "packages": {
            "node_modules/a": {"version": "1", "license": "MIT"},
            "node_modules/b/node_modules/a": {"version": "1", "license": "BSD-3-Clause"},
            "node_modules/b": {"version": "2", "license": "https://example.invalid/private-sample"},
        }})
        result = self.operation("licenses", src, allowed=["MIT", "BSD-3-Clause"])
        self.assertEqual((result["review"], result["unknown"]), (1, 1))
        self.assertNotIn("private-sample", json.dumps(self.saved(result)))

    def test_sbom_diff_multiversion_and_changed_declarations(self):
        before = self.file("old.json", {"lockfileVersion": 3, "packages": {
            "node_modules/a": {"version": "1"}, "node_modules/b/node_modules/a": {"version": "2"},
            "node_modules/c": {"version": "1"}, "node_modules/d": {"version": "1", "license": "MIT"},
        }})
        after = self.file("new.json", {"lockfileVersion": 3, "packages": {
            "node_modules/a": {"version": "2"}, "node_modules/b": {"version": "1"},
            "node_modules/d": {"version": "1", "license": "ISC"},
        }})
        result = self.operation("sbom_diff", after, baseline=before)
        self.assertEqual([result[k] for k in ("added", "removed", "changed")], [1, 1, 2])
        self.assertEqual(self.saved(result)["changed"][0]["name"], "a")

    def test_invalid_inputs_do_not_emit_untrusted_messages(self):
        cases = [("bogus.json", {}), ("package-lock.json", '{"packages":{},"packages":{}}'),
                 ("Pipfile.lock", "{private-sample"), ("uv.lock", "private-sample=bad"),
                 ("Cargo.lock", b"\x00\xff"), ("package-lock.json", '{"lockfileVersion":9}')]
        for name, body in cases:
            with self.subTest(name=name):
                with self.assertRaises(ValueError) as caught:
                    self.operation("sbom", self.file(name, body))
                self.assertNotIn("private-sample", str(caught.exception))

    def test_streamed_sha2_match_mismatch_and_invalid_expected(self):
        data = b"defensive fixture\n" * 90000
        src = self.file("sample.data", data)
        for algorithm in ("sha256", "sha384", "sha512"):
            expected = hashlib.new(algorithm, data).hexdigest().upper()
            result = self.operation("checksum", src, expected=expected)
            self.assertTrue(result["matched"])
            self.assertEqual((result["algorithm"], result["bytes"]), (algorithm, len(data)))
        self.assertFalse(self.operation("checksum", src, expected="0" * 64)["matched"])
        for invalid in ("g" * 64, "a" * 32, "a" * 65, ""):
            with self.assertRaises(ValueError):
                self.operation("checksum", src, expected=invalid)

    @staticmethod
    def mach(cpu=0x0100000C):
        return struct.pack("<8I", 0xFEEDFACF, cpu, 0, 2, 0, 0, 0, 0)

    def test_binary_info_pe_elf_macho(self):
        pe = bytearray(512)
        pe[:2] = b"MZ"
        struct.pack_into("<I", pe, 60, 128)
        struct.pack_into("<4sHHIIIHHH", pe, 128, b"PE\0\0", 0x8664, 1, 0, 0, 0, 240, 2, 0x20b)
        be = b"\x7fELF\x01\x02\x01" + bytes(9) + struct.pack(">HHIIIIIHHHHHH", 2, 20, 1, 0, 0, 0, 0, 52, 0, 0, 0, 0, 0)
        le = b"\x7fELF\x02\x01\x01" + bytes(9) + struct.pack("<HHIQQQIHHHHHH", 3, 62, 1, 0, 0, 0, 0, 64, 0, 0, 0, 0, 0)
        for data, fmt, arch, bits, endian in (
            (bytes(pe), "PE", "x86_64", 64, "little"), (be, "ELF", "ppc", 32, "big"),
            (le, "ELF", "x86_64", 64, "little"), (self.mach(), "Mach-O", "arm64", 64, "little"),
        ):
            with self.subTest(fmt=fmt):
                result = self.operation("binary_info", self.file("sample.data", data))
                self.assertEqual(result["format"], fmt)
                info = result["architectures"][0]
                self.assertEqual((info["cpu"], info["bits"], info["endian"]), (arch, bits, endian))

    def test_binary_info_universal_and_bad_slice_bounds(self):
        cpu = 0x01000007
        fat = (struct.pack(">II", 0xCAFEBABE, 2) + struct.pack(">IIIII", cpu, 0, 48, 32, 0) +
               struct.pack(">IIIII", 0x0100000C, 0, 80, 32, 0) + self.mach(cpu) + self.mach())
        result = self.operation("binary_info", self.file("universal", fat))
        self.assertEqual([c["cpu"] for c in result["architectures"]], ["x86_64", "arm64"])
        for data in (fat[:-1], b"MZ", b"MZ" + bytes(58) + b"\xff" * 4, b"\x7fELF",
                     b"\xca\xfe\xba\xbe\x00\x00\x00\x3d", b"text", self.mach()[:28]):
            with self.assertRaises(ValueError):
                self.operation("binary_info", self.file("broken", data))

    def test_binary_info_pe32_and_mach64_table(self):
        pe = bytearray(512)
        pe[:2] = b"MZ"
        struct.pack_into("<I", pe, 60, 80)
        struct.pack_into("<4sHHIIIHHH", pe, 80, b"PE\0\0", 0x14C, 1, 0, 0, 0, 224, 0x2002, 0x10B)
        result = self.operation("binary_info", self.file("header32", bytes(pe)))["architectures"][0]
        self.assertEqual((result["cpu"], result["bits"], result["kind"]), ("x86", 32, "dll"))
        thin = struct.pack(">7I", 0xFEEDFACE, 18, 0, 1, 0, 0, 0)
        container = struct.pack(">IIIIQQII", 0xCAFEBABF, 1, 18, 0, 40, len(thin), 0, 0) + thin
        result = self.operation("binary_info", self.file("universal64", container))["architectures"][0]
        self.assertEqual((result["cpu"], result["bits"], result["endian"]), ("ppc", 32, "big"))

    def sarif(self, results, **extra):
        return self.file("quality.sarif", {"version": "2.1.0", "runs": [{
            "tool": {"driver": {"name": "private-sample"}},
            "results": [{"message": {"text": "private-sample"}, **r} for r in results], **extra}]})

    def test_sarif_levels_status_and_acceptance(self):
        src = self.sarif([{"level": "error", "baselineState": "absent"},
                          {"level": "error", "suppressions": [{"kind": "external", "status": "accepted"}]},
                          {"level": "none", "kind": "pass"}, {"level": "note"},
                          {"suppressions": [{"kind": "inSource", "status": "underReview"}]}])
        result = self.operation("sarif", src, threshold="warning")
        self.assertEqual((result["total"], result["triggered"], result["passed"]), (5, 1, False))
        report = self.saved(result)
        self.assertEqual(report["attention"], [{"run": 1, "result": 5, "level": "warning"}])
        self.assertNotIn("private-sample", json.dumps([report, result]))
        self.assertTrue(self.operation("sarif", src, threshold="error")["passed"])

    def test_sarif_driver_defaults_and_invocation_overrides(self):
        tool = {"driver": {"name": "sample", "rules": [{"id": "rule", "defaultConfiguration": {"level": "error"}}]}}
        invocation = {"executionSuccessful": True, "ruleConfigurationOverrides": [
            {"descriptor": {"id": "rule"}, "configuration": {"level": "note"}}]}
        src = self.sarif([{"ruleId": "rule"}, {"rule": {"index": 0}, "provenance": {"invocationIndex": 0}},
                          {"ruleIndex": 0, "level": "warning"}], tool=tool, invocations=[invocation])
        report = self.operation("sarif", src)
        self.assertEqual(report["levels"], {"none": 0, "note": 1, "warning": 1, "error": 1})
        self.assertEqual((report["triggered"], report["passed"]), (1, False))
        src = self.sarif([], invocations=[{"executionSuccessful": True, "toolExecutionNotifications": [{"level": "error"}]}])
        self.assertTrue(self.operation("sarif", src)["incomplete"])

    def test_sarif_incomplete_is_not_a_pass(self):
        src = self.sarif([], invocations=[{"executionSuccessful": False}])
        self.assertFalse(self.operation("sarif", src)["passed"])
        for obj in ({"version": "2.1.0", "runs": []}, {"version": "2.1.0", "runs": None}):
            self.assertFalse(self.operation("sarif", self.file("report.sarif", obj))["passed"])
        for src in (self.sarif([{"level": "typo"}]), self.file("other.sarif", {"runs": []})):
            with self.assertRaises(ValueError):
                self.operation("sarif", src)

    def test_policy_conftest_redacts_all_text_and_counts_exceptions(self):
        src = self.file("policy.json", [{"filename": "private-sample", "successes": 2,
                                         "warnings": [{"msg": "private-sample"}], "exceptions": [{}]}])
        result = self.operation("policy", src)
        self.assertEqual((result["successes"], result["warnings"], result["exceptions"]), (2, 1, 1))
        self.assertTrue(result["passed"])
        self.assertFalse(self.operation("policy", src, fail_on_warning=True)["passed"])
        self.assertNotIn("private-sample", json.dumps([result, self.saved(result)]))
        self.assertFalse(self.operation("policy", self.file("empty.json", []))["passed"])
        self.assertFalse(self.operation("policy", self.file("fail.json", [{"successes": 0, "failures": [{}]}]))["passed"])
        with self.assertRaises(ValueError):
            self.operation("policy", self.file("malformed.json", [{"successes": -1}]))

    def test_policy_does_not_treat_skips_or_exceptions_as_successes(self):
        src = self.file("skips.json", [{"successes": 0, "exceptions": [{}], "skipped": [{}, {}]}])
        report = self.operation("policy", src)
        self.assertEqual((report["skipped"], report["passed"]), (2, False))

    def test_report_positions_capped_while_totals_stay_exact(self):
        logs = self.operation("logs", self.file("run.txt", "error\n" * 105))
        self.assertEqual((logs["attention"], len(self.saved(logs)["attention_lines"])), (105, 100))
        sarif = self.operation("sarif", self.sarif([{"level": "error"}] * 105))
        self.assertEqual((sarif["triggered"], len(self.saved(sarif)["attention"])), (105, 100))

    def test_logs_fixed_vocab_only_and_line_numbers(self):
        lines = ["2026-01-02 03:04:05 [INFO] private-sample: error",
                 '{"level":"warn","status":403,"message":"private-sample"}',
                 '{"severity":"error","status_code":503,"user":"private-sample"}',
                 '203.0.113.4 - - [y] "GET /private-sample HTTP/1.1" 201 2',
                 '{"message":"private-sample"', "", "[DEBUG] private-sample"]
        result = self.operation("logs", self.file("app.log", "\n".join(lines)))
        report = self.saved(result)
        self.assertEqual((result["lines"], result["malformed"], result["blank"]), (7, 1, 1))
        self.assertEqual((report["levels"]["info"], report["levels"]["warning"], report["levels"]["error"]),
                         (1, 1, 1))
        self.assertEqual([report["http"][k] for k in ("2xx", "4xx", "5xx")], [1, 1, 1])
        self.assertEqual(report["attention_lines"], [2, 3])
        self.assertNotIn("private-sample", json.dumps([report, result]))
        self.assertNotIn("203.0.113.4", json.dumps([report, result]))

    def test_access_log_ignores_level_words_and_status_in_requested_path(self):
        line = '203.0.113.4 - - [y] "GET /error?status=500 HTTP/1.1" 200 2'
        summary = self.operation("logs", self.file("access.log", line))
        self.assertEqual((summary["attention"], summary["http"]["2xx"]), (0, 1))

    def test_restrictions_and_bounds(self):
        with self.assertRaises(ValueError):
            self.operation("logs", "../outside")
        with self.assertRaises(ValueError):
            self.operation("logs", self.file("long.log", b"X" * 1_048_577))
        with self.assertRaises(ValueError):
            self.operation("logs", self.file("not-text.log", b"\x89\x00\xff"))
        with self.assertRaises(ValueError):
            defense.run("defense.unknown", {}, self.ctx)


if __name__ == "__main__":
    unittest.main()
