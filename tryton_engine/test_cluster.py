"""Keep test database routing separate from working books."""

import os
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tryton_engine as engine
from tryton_engine import cluster


class TestCluster(unittest.TestCase):
    def test_same_host_cannot_target_wrong_port(self):
        uri = "postgresql://tryton:" + ("a" * 48) + "@127.0.0.1:"
        with patch.object(cluster, "PORT", 53001):
            cluster.check_uri(uri + "53001/")
            for port in ("15488", "53002", "5432"):
                with self.assertRaises(ValueError):
                    cluster.check_uri(uri + port + "/")

    def test_invalid_cluster_cannot_fall_back(self):
        with tempfile.TemporaryDirectory() as other:
            with patch.dict(os.environ, OWNBOOK_TEST_CLUSTER=other):
                with self.assertRaisesRegex(ValueError, "Invalid temporary"):
                    runpy.run_path(cluster.__file__)

    def test_disk_failure_reports_recovery_without_sensitive_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            (store / "initialized").touch()
            for message in ("psycopg.errors.DiskFull", "No space left on device"):
                result = subprocess.CompletedProcess(
                    [], 1, "", message + ": private/path"
                )
                with (
                    patch.object(engine, "STORE", store),
                    patch.object(engine.subprocess, "run", return_value=result),
                ):
                    with self.assertRaisesRegex(
                        ValueError, "Keep the original backup"
                    ) as error:
                        engine.invoke("create")
                    self.assertNotIn("private/path", str(error.exception))

    def test_volume_is_scoped_and_probe_failure_is_actionable(self):
        with (
            patch.object(cluster, "TEST", None),
            patch.object(cluster.subprocess, "run") as probe,
        ):
            probe.return_value.stdout = "Filesystem 1024-blocks Used Available Capacity Mounted on\n/dev/vdb1 100 87 13 87% /data\n"
            self.assertEqual(cluster.database_free_bytes(), 13 * 1024)
            self.assertEqual(
                probe.call_args.args[0][1:5],
                [
                    "--context",
                    "colima-ledgerarchive",
                    "exec",
                    "ledgerarchive-accounting-pg",
                ],
            )
            for failure in ("", "header\ninvalid"):
                probe.return_value.stdout = failure
                with self.assertRaisesRegex(ValueError, "Could not check"):
                    cluster.database_free_bytes()
            probe.side_effect = subprocess.TimeoutExpired("docker", 8)
            with self.assertRaisesRegex(ValueError, "Could not check"):
                cluster.database_free_bytes()

    def test_private_cluster_does_not_probe_colima(self):
        with (
            patch.object(cluster, "TEST", "private"),
            patch.object(cluster, "STORE", Path(__file__).parent),
            patch.object(cluster.subprocess, "run") as probe,
        ):
            self.assertGreaterEqual(cluster.database_free_bytes(), 0)
            probe.assert_not_called()
