"""Check daily catch-up, source changes and the failure signal without scheduling jobs."""
import json
import tempfile
from datetime import datetime
from pathlib import Path
from subprocess import CompletedProcess
import sys
from unittest import TestCase, mock, skipIf

from . import runner


class Scheduling(TestCase):
    def test_source_and_date(self):
        start = datetime(2026, 8, 2, 1)
        first = runner.plan({}, "one", start)
        self.assertEqual(first["mode"], "change")
        from tests.generated_companies import FAULTS
        self.assertGreaterEqual(first["pairs"], len(FAULTS))
        self.assertIsNone(runner.plan(first, "one", start))
        self.assertEqual(runner.plan(first, "two", start)["mode"], "change")
        due = runner.plan(first, "one", start.replace(hour=11))
        self.assertEqual(due["mode"], "daily")
        self.assertEqual(due["pairs"], 64 * len(FAULTS))
        self.assertGreaterEqual(first["seed"], due["seed"] + due["pairs"])
        later = runner.plan(due, "one", start.replace(day=3, hour=5))
        self.assertGreater(later["seed"], due["seed"]+due["pairs"])

    def test_watch_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for path in ("operations.py", "ledger_views.py", "twenty/records.py", "twenty/workspace.json",
                         "web/pages/reports/period.ts", "web/movement.ts", "qbo_files/a.py", "xero_files/b.py",
                         "examples/Journal.csv", "twenty/src/new-page.tsx", "twenty/new-host.js",
                         "twenty/compose", "twenty/compose.yaml", "twenty/onboarding/install.cjs",
                         "tests/test_clean_start.py", "tests/sample_book.py",
                         "desktop/payload.py", "windows/main.go", "macos/launch.sh", "brand/shell.css"):
                before = runner.fingerprint(root)
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("changed")
                self.assertNotEqual(before, runner.fingerprint(root))
            before = runner.fingerprint(root)
            for path in ("data/local.csv", "twenty/.twenty/generated.ts", "web/dist/app.js",
                         "twenty/node_modules/tool/index.js", "output/windows/build.py"):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("ignored")
            self.assertEqual(before, runner.fingerprint(root))

    @skipIf(sys.platform == "win32", "macOS launch agent")
    def test_failure_persists(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(runner, "REPORTS", Path(d)), \
                mock.patch.object(runner, "notify") as alert, \
                mock.patch.object(runner.subprocess, "run", return_value=CompletedProcess([],1)):
            self.assertEqual(runner.run("change"), 1)
            self.assertEqual(json.loads((Path(d)/"latest.json").read_text())["status"], "failed")
            self.assertTrue((Path(d)/"failures.log").exists())
            alert.assert_called_once()

    def test_empty_or_skipped_suite_cannot_pass(self):
        for output in ("Ran 0 tests in 0s\n\nOK\n", "Ran 1 test in 0.01s\n\nOK (skipped=1)\n",
                       "Ran 23 tests in 2s\n"):
            with self.assertRaises(ValueError):
                runner.check_log("regression", output, {})
        self.assertEqual(runner.check_log("postgres", "Ran 5 tests in 1s\n\nOK (skipped=2)\n", {}),
                         dict(tests=5, skipped=2, executed=3))

    @skipIf(sys.platform == "win32", "macOS launch agent")
    def test_timeout_does_not_discard_evidence_or_skip_other_checks(self):
        from subprocess import TimeoutExpired

        self.assertEqual(runner.step_timeout("companies", 64), 3600)
        self.assertGreater(runner.step_timeout("companies", 3968), 3968 * 1.1)

        def simulate(args, *, stdout, timeout, **kwargs):
            if "migration_quality.campaign" in args:
                stdout.write("3264 pairs checked\n")
                raise TimeoutExpired(args, timeout)
            stdout.write("Ran 1 test in 1s\n\nOK\n")
            return CompletedProcess(args, 0)

        with tempfile.TemporaryDirectory() as d, mock.patch.object(runner, "REPORTS", Path(d)), \
                mock.patch.object(runner, "ROOT", Path(d)), mock.patch.object(runner, "notify") as alert, \
                mock.patch.object(runner.subprocess, "run", side_effect=simulate):
            pg = Path(d)/"data/migration-audit/pg-tools/local/bin/pg_ctl"
            pg.parent.mkdir(parents=True)
            pg.touch()
            self.assertEqual(runner.run("daily"), 1)
            result = json.loads((Path(d)/"daily.json").read_text())
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["steps"]["companies"]["exit"], 124)
            self.assertEqual(result["steps"]["postgres"]["executed"], 1)
            self.assertIn("3264 pairs checked", (Path(d)/"failures.log").read_text())
            alert.assert_called_once()

    def test_interrupted_rotation_preserves_new_and_existing_replay_keys(self):
        from argparse import Namespace
        from . import campaign

        with tempfile.TemporaryDirectory() as d, mock.patch("builtins.print"):
            pending = Path(d)/"pending.json"
            old = dict(provider="xero", seed=112, fault="trial")
            pending.write_text(json.dumps([old]))
            args = Namespace(pending=pending, seed=555, pairs=1, provider=None, fault="trial")
            with mock.patch.object(campaign, "exercise", side_effect=[
                    "rejected", AssertionError("unexpected import"), KeyboardInterrupt()]):
                with self.assertRaises(KeyboardInterrupt):
                    campaign.checked_run(args)
            self.assertCountEqual(json.loads(pending.read_text()),
                                  [old, dict(provider="quickbooks", seed=555, fault="trial")])
            with mock.patch.object(campaign, "exercise", return_value="rejected") as exercise:
                self.assertFalse(campaign.checked_run(args))
                self.assertEqual(exercise.call_count, 4)
                self.assertEqual(json.loads(pending.read_text()), [])

    def test_rotation_needs_both_providers_and_correct_outcomes(self):
        from .campaign import FAULTS
        work = dict(pairs=len(FAULTS), seed=23)
        clean = sum(reason is None for reason in FAULTS.values())
        bad = len(FAULTS) - clean
        counts = {"quickbooks.restored": clean, "xero.restored": clean,
                  "quickbooks.rejected": bad, "xero.rejected": bad}
        summary = dict(**work, counts=counts, failures=0)
        self.assertEqual(runner.check_log("companies", "replay\n"+json.dumps(summary), work)["counts"], counts)
        for change in (dict(seed=4), dict(pairs=1), dict(failures=1),
                       dict(counts={"quickbooks.rejected": 2*len(FAULTS)}),
                       dict(counts={**counts, "xero.restored": clean-1, "xero.rejected": bad+1})):
            with self.assertRaises(ValueError):
                runner.check_log("companies", json.dumps({**summary, **change}), work)

    def test_unknown_replay_is_retained(self):
        from argparse import Namespace
        from . import campaign
        with tempfile.TemporaryDirectory() as d:
            pending = Path(d)/"pending.json"
            cases = [dict(provider="unknown", seed=112, fault="trial")]
            pending.write_text(json.dumps(cases))
            with self.assertRaisesRegex(ValueError, "Unknown pending"):
                campaign.checked_run(Namespace(pending=pending))
            self.assertEqual(json.loads(pending.read_text()), cases)

    def test_regression_replay(self):
        from argparse import Namespace
        from . import campaign

        issue = dict(provider="xero", seed=112, fault="trial")
        good, bad = dict(failures=[]), dict(failures=[issue])
        with tempfile.TemporaryDirectory() as d, mock.patch.object(campaign, "run",
                side_effect=[bad, bad, good, good, good]) as run:
            args = Namespace(seed=112, pairs=8, provider=None, fault=None, pending=Path(d)/"pending.json")
            self.assertTrue(campaign.checked_run(args))
            args.seed += 1000
            self.assertTrue(campaign.checked_run(args))
            self.assertEqual(run.call_args_list[1], mock.call(112, 1, "xero", "trial"))
            self.assertFalse(campaign.checked_run(args))
            self.assertEqual(json.loads(args.pending.read_text()), [])
