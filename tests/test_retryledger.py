import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from retryledger import reconcile

ROOT = Path(__file__).resolve().parents[1]


class RetryLedgerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = temp.name
        self.index = 0

    def report(self, attempt, body, shard="worker", *, raw=False):
        self.index += 1
        path = Path(self.directory) / f"{self.index}.xml"
        path.write_text(body if raw else f'<testsuite name="suite">{body}</testsuite>', encoding="utf-8")
        return attempt, shard, path

    def cli(self, *reports):
        arguments = []
        for report in reports:
            arguments += ["--report", *map(str, report)]
        return subprocess.run([sys.executable, str(ROOT / "retryledger.py"), *arguments],
                              text=True, capture_output=True, check=False)

    def test_sample_cli_keeps_untouched_pass_and_failure(self):
        result = self.cli((2, "linux", ROOT / "examples/retry.xml"),
                          (1, "linux", ROOT / "examples/baseline.xml"))
        self.assertEqual(result.returncode, 1, result.stderr)
        parsed = json.loads(result.stdout)
        self.assertEqual(parsed["summary"], {"passed": 1, "flaky": 1, "failed": 1, "skipped": 0})
        self.assertEqual([row["status"] for row in parsed["tests"]], ["flaky", "failed", "passed"])

    def test_flaky_recovery_exit_zero(self):
        baseline = self.report(1, '<testcase name="test"><failure/></testcase>')
        retry = self.report(3, '<testcase name="test"/>')
        result = self.cli(baseline, retry)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["tests"][0]["attempts"], [
            {"attempt": 1, "status": "failed"}, {"attempt": 3, "status": "passed"}])

    def test_later_failure_overrides_prior_recovery(self):
        passed = '<testcase name="test"/>'
        failed = '<testcase name="test"><failure/></testcase>'
        result = reconcile([self.report(1, failed), self.report(2, passed), self.report(3, failed)])
        self.assertEqual(result["summary"]["failed"], 1)

    def test_same_name_on_separate_shards_is_independent(self):
        a = self.report(1, '<testcase name="shared"><skipped/></testcase>', "a")
        b = self.report(1, '<testcase name="shared"/>', "b")
        self.assertEqual([row["status"] for row in reconcile([a, b])["tests"]], ["skipped", "passed"])

    def test_duplicate_id_rejected(self):
        report = self.report(1, '<testcase name="same"/><testcase name="same"/>')
        result = self.cli(report)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("duplicate test identity", result.stderr)

    def test_unknown_retry_id_rejected(self):
        result = self.cli(self.report(1, '<testcase name="a"/>'),
                          self.report(2, '<testcase name="b"/>'))
        self.assertEqual(result.returncode, 2)
        self.assertIn("absent from", result.stderr)

    def test_missing_baseline_and_duplicate_attempt_rejected(self):
        baseline = self.report(1, '<testcase name="a"/>')
        retry = self.report(2, '<testcase name="a"/>')
        for reports, error in [([retry], "baseline is missing"),
                               ([baseline, baseline], "duplicate report")]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                reconcile(reports)

    def test_dtd_and_embedded_retries_rejected(self):
        dtd = self.report(1, '<!DOCTYPE testsuite><testsuite/>', raw=True)
        sure = self.report(1, '<testcase name="a"><flakyFailure/></testcase>')
        for report, error in [(dtd, "document types"), (sure, "separate retry attempts")]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                reconcile([report])

    def test_nested_suites_disambiguate_classless_names(self):
        report = self.report(1, '<testsuite name="a"><testcase name="same"/></testsuite>'
                                '<testsuite name="b"><testcase name="same"/></testsuite>')
        self.assertEqual([row["suite"] for row in reconcile([report])["tests"]],
                         [["suite", "a"], ["suite", "b"]])

    def test_empty_baseline_is_not_a_passing_result(self):
        with self.assertRaisesRegex(ValueError, "no test cases"):
            reconcile([self.report(1, '')])

    def test_utf16_report_is_rejected(self):
        path = Path(self.directory) / "utf16.xml"
        path.write_bytes('<!DOCTYPE testsuite><testsuite/>'.encode("utf-16-le"))
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            reconcile([(1, "worker", path)])
