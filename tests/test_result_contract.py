"""Contract tests using only synthetic module returns, without a registry or a Store."""
from copy import deepcopy
import unittest

from aiwb.base import WorkError
from aiwb.engine import validate_operation_result


class ResultContract(unittest.TestCase):
    op = "appqa.test_report"

    def report(self, passed=1, failed=0, errors=0, skipped=0, extra=()):
        counts = dict(passed=passed, failed=failed, errors=errors, skipped=skipped)
        counts["total"] = sum(counts.values())
        findings = ([("test_failures", "fail")] if failed or errors else []) + list(extra)
        if counts["total"] == skipped:
            findings.append(("no_tests", "review"))
        levels = {level for _, level in findings}
        return dict(
            format="junit",
            counts=counts,
            failures=[{"status": s, "name": "SYNTHETIC_ROW"} for s in
                      (["failed"] * failed + ["errors"] * errors)[:50]],
            findings=[{"code": code, "level": level, "action": "check"} for code, level in findings],
            verdict="fail" if "fail" in levels else "review" if levels else "pass",
            report="example.json", slowest=[],
        )

    def invalid(self, result, field, op=None):
        with self.assertRaises(WorkError) as caught:
            validate_operation_result(op or self.op, result)
        self.assertEqual(caught.exception.code, "invalid_result")
        self.assertEqual(caught.exception.context, {"field": field})
        self.assertNotIn("SYNTHETIC_ROW", str(caught.exception.data()))

    def test_valid_and_unchanged(self):
        for result in (
            self.report(), self.report(passed=0), self.report(passed=0, skipped=3),
            self.report(skipped=1), self.report(failed=2, errors=1),
            self.report(failed=49, errors=8), self.report(extra=[("incomplete", "review")]),
            self.report(extra=[("runner_failed", "fail")]),
            self.report(failed=1, extra=[("incomplete", "review")]),
        ):
            with self.subTest(verdict=result["verdict"], counts=result["counts"]):
                original = deepcopy(result)
                validate_operation_result(self.op, result)
                self.assertEqual(result, original)

    def test_counts_are_exact_nonnegative_integers(self):
        for value in (True, False, -1, 1.0, "1", None):
            with self.subTest(value=value):
                result = self.report()
                result["counts"]["passed"] = value
                self.invalid(result, "counts")
        result = self.report()
        del result["counts"]["total"]
        self.invalid(result, "counts")
        result = self.report()
        result["counts"]["total"] = 0
        self.invalid(result, "counts.total")

    def test_failure_details_follow_counts_and_the_fifty_row_cap(self):
        result = self.report(errors=1)
        result["failures"][0]["status"] = "failed"
        self.invalid(result, "failures.status")
        result["failures"][0]["status"] = ["errors"]
        self.invalid(result, "failures.status")
        result = self.report(failed=50, errors=2)
        result["failures"].pop()
        self.invalid(result, "failures")
        result = self.report(extra=[("runner_failed", "fail")])
        result["failures"].append({"status": "failed"})
        self.invalid(result, "failures")

    def test_findings_and_verdict(self):
        result = self.report(errors=1)
        result["findings"] = []
        self.invalid(result, "findings.test_failures")
        result = self.report(passed=0, skipped=1)
        result["findings"] = []
        self.invalid(result, "findings.no_tests")
        result = self.report()
        result["findings"] = [{"code": "runner_failed", "level": "review"}]
        self.invalid(result, "findings.level")
        result = self.report(failed=1)
        result["verdict"] = "pass"
        self.invalid(result, "verdict")
        result["findings"] = [None]
        self.invalid(result, "findings")

    def test_flutter_exit_code_and_startup(self):
        op = "appqa.flutter_test"
        result = self.report(passed=0, extra=[("runner_failed", "fail"), ("test_startup", "fail")])
        result.update(format="flutter", exit_code=1)
        validate_operation_result(op, result)
        result["exit_code"] = True
        self.invalid(result, "exit_code", op)
        result = self.report()
        result.update(format="flutter", exit_code=1)
        self.invalid(result, "exit_code", op)

    def test_other_operations_and_transport_failures(self):
        validate_operation_result("diagram.flowchart", {"svg": "example.svg"})
        validate_operation_result("appqa.ipa", {"verdict": "review"})
        validate_operation_result("custom.run", {"counts": {"total": False}})
        for value in ([], {"value": float("nan")}, {"value": object()}):
            with self.subTest(value=type(value).__name__), self.assertRaises(WorkError) as caught:
                validate_operation_result("custom.run", value)
            self.assertEqual(caught.exception.code, "invalid_result")
