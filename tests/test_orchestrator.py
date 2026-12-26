import unittest

from control_center.config import from_env
from control_center.orchestrator import make_tasks, _direction, _task_status, _overall_status, _workbook_health, _exchange_status


class OrchestratorPlanTests(unittest.TestCase):
    def env(self):
        return {
            "RUN_ICHIMOKU": "true", "ICHI_EXCHANGES": "Wallex,Bitpin",
            "RUN_SUPERTREND": "true", "ST_EXCHANGES": "Binance,Wallex",
            "RUN_GOLD": "true", "GOLD_EXCHANGES": "Kifpool",
            "CRYPTO_DIRECTION": "SELL", "GOLD_DIRECTION": "BOTH",
            "PREFLIGHT_ONLY": "true",
        }

    def test_builds_tasks_only_for_selected_repositories_and_exchanges(self):
        tasks = make_tasks(from_env(self.env()))
        self.assertEqual(len(tasks), 4)
        ichi = [x for x in tasks if x["scanner"] == "Ichimoku"]
        self.assertEqual([x["exchanges"][0] for x in ichi], ["Bitpin", "Wallex"])
        st = next(x for x in tasks if x["scanner"] == "SuperTrend")
        self.assertEqual(st["direction"], "SELL")
        self.assertEqual(st["inputs"]["scan_binance"], "true")
        self.assertEqual(st["inputs"]["scan_wallex"], "true")
        gold = next(x for x in tasks if x["scanner"] == "Gold High Quality")
        self.assertEqual(gold["inputs"]["direction"], "BOTH")

    def test_unchecked_repository_creates_no_task(self):
        config = from_env({
            "RUN_SUPERTREND": "true", "ST_EXCHANGES": "Tabdeal",
            "RUN_GOLD": "false",
        })
        tasks = make_tasks(config)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["scanner"], "SuperTrend")
        self.assertEqual(tasks[0]["exchanges"], ["Tabdeal"])


    def test_artifact_download_does_not_forward_auth_to_redirect_host(self):
        from control_center.orchestrator import GitHub
        from email.message import Message
        from io import BytesIO
        from unittest import mock
        import urllib.error

        headers = Message()
        headers["Location"] = "https://signed-storage.example/artifact.zip"
        redirect = urllib.error.HTTPError(
            "https://api.github.com/artifact", 302, "Found", headers, BytesIO()
        )
        opener = mock.Mock()
        opener.open.side_effect = redirect

        with (
            mock.patch(
                "control_center.orchestrator.urllib.request.build_opener",
                return_value=opener,
            ),
            mock.patch(
                "control_center.orchestrator.urllib.request.urlopen",
                return_value=BytesIO(b"zip-data"),
            ) as storage_open,
        ):
            result = GitHub("test-token").artifact_zip("owner/repo", 123)

        self.assertEqual(result, b"zip-data")
        api_request = opener.open.call_args.args[0]
        self.assertEqual(api_request.get_header("Authorization"), "Bearer test-token")
        storage_request = storage_open.call_args.args[0]
        self.assertIsNone(storage_request.get_header("Authorization"))
        self.assertEqual(storage_request.full_url, "https://signed-storage.example/artifact.zip")

    def test_direction_detection(self):
        self.assertEqual(_direction({"Direction": "buy"}), "BUY")
        self.assertEqual(_direction({"Category": "Ichimoku Sell"}), "SELL")
        self.assertEqual(_direction({"Category": "unknown"}), "")


    def test_partial_status_when_one_source_is_failed_but_data_exists(self):
        failed = {"conclusion": "failure"}
        self.assertEqual(_task_status(failed, 1, ["one exchange failed"]), "PARTIAL")
        self.assertEqual(_overall_status([
            {"status": "SUCCESS"}, {"status": "PARTIAL"}
        ], 2), "PARTIAL")

    def test_complete_status_requires_every_task_to_succeed(self):
        self.assertEqual(_task_status({"conclusion": "success"}, 1, []), "SUCCESS")
        self.assertEqual(_overall_status([
            {"status": "SUCCESS"}, {"status": "SUCCESS"}
        ], 2), "COMPLETE")

    def test_missing_workbook_is_not_reported_as_success(self):
        self.assertEqual(_task_status({"conclusion": "success"}, 0, ["artifact missing"]), "FAILED")
        self.assertEqual(_overall_status([
            {"status": "FAILED"}, {"status": "SUCCESS"}
        ], 1), "PARTIAL")
        self.assertEqual(_overall_status([
            {"status": "FAILED"}
        ], 0), "FAILED")

    def test_symbol_diagnostics_make_exchange_partial(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from openpyxl import Workbook

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.xlsx"
            wb = Workbook()
            status = wb.active
            status.title = "Exchange_Status"
            status.append(["Exchange", "Status", "Errors"])
            status.append(["Wallex", "SUCCESS", 0])
            diagnostics = wb.create_sheet("Scan_Diagnostics")
            diagnostics.append(["Pair", "Scan_Status"])
            diagnostics.append(["BTCUSDT", "ANALYZED"])
            diagnostics.append(["ETHUSDT", "NO_CURRENT_BAR"])
            wb.save(path)
            wb.close()

            health = _workbook_health(path, "Wallex")
            wallex = health["wallex"]
            state, details = _exchange_status(
                wallex, {"conclusion": "success"}, 1, []
            )
            self.assertEqual(state, "PARTIAL")
            self.assertIn("not_analyzed=1", details)


    def test_missing_symbol_diagnostics_are_unverified_not_complete(self):
        state, details = _exchange_status(
            {"source_status": "SUCCESS", "errors": 0, "diagnostic_total": 0,
             "diagnostic_analyzed": 0, "diagnostic_skipped": 0, "evidence": []},
            {"conclusion": "success"}, 1, []
        )
        self.assertEqual(state, "UNVERIFIED")
        self.assertIn("cannot be verified", details)


    def test_partial_report_is_saved_when_another_artifact_download_fails(self):
        import zipfile
        from io import BytesIO
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest import mock
        from openpyxl import Workbook, load_workbook
        from control_center import orchestrator

        workbook_bytes = BytesIO()
        source_wb = Workbook()
        source_wb.active.title = "Confirmed_Signals"
        source_wb.active.append(["Symbol", "Direction"])
        source_wb.create_sheet("Recent_Signals").append(["Symbol", "Direction"])
        source_wb.create_sheet("Exchange_Status").append(["Exchange", "Status", "Errors"])
        source_wb["Exchange_Status"].append(["Wallex", "SUCCESS", 0])
        diagnostics = source_wb.create_sheet("Scan_Diagnostics")
        diagnostics.append(["Pair", "Scan_Status"])
        diagnostics.append(["BTCUSDT", "ANALYZED"])
        diagnostics.append(["ETHUSDT", "NO_CURRENT_BAR"])
        source_wb.save(workbook_bytes)
        source_wb.close()

        archive_bytes = BytesIO()
        with zipfile.ZipFile(archive_bytes, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("MEVERD_Wallex_Scan.xlsx", workbook_bytes.getvalue())

        class FakeAPI:
            def artifacts(self, repo, run_id):
                return [{"id": run_id, "name": "source-report", "expired": False}]

            def artifact_zip(self, repo, artifact_id):
                if repo == "owner/bad":
                    raise RuntimeError("simulated storage outage")
                return archive_bytes.getvalue()

        tasks = [
            {"task": {"scanner": "Ichimoku", "repo": "owner/good",
                      "workflow": "wallex.yml", "exchanges": ["Wallex"], "direction": "BOTH"},
             "run": {"id": 11, "conclusion": "success", "html_url": "https://example.test/11"},
             "failures": []},
            {"task": {"scanner": "SuperTrend", "repo": "owner/bad",
                      "workflow": "multi.yml", "exchanges": ["Nobitex"], "direction": "BOTH"},
             "run": {"id": 12, "conclusion": "success", "html_url": "https://example.test/12"},
             "failures": []},
        ]

        with TemporaryDirectory() as tmp:
            with mock.patch.object(orchestrator, "OUTPUT", Path(tmp)):
                report, overall = orchestrator.collect_and_report(FakeAPI(), tasks)
            self.assertTrue(report.exists())
            self.assertEqual(overall, "PARTIAL")
            result_wb = load_workbook(report, read_only=True, data_only=True)
            try:
                summary = {row[0]: row[1] for row in result_wb["Run_Summary"].iter_rows(
                    min_row=2, values_only=True
                )}
                self.assertEqual(summary["overall_status"], "PARTIAL")
                rows = list(result_wb["Scanner_Status"].iter_rows(values_only=True))
                headers = rows[0]
                wallex = dict(zip(headers, rows[1]))
                nobitex = dict(zip(headers, rows[2]))
                self.assertEqual(wallex["Exchange_Status"], "PARTIAL")
                self.assertEqual(nobitex["Exchange_Status"], "FAILED")
                self.assertIn("storage outage", nobitex["Failure_Details"])
            finally:
                result_wb.close()


if __name__ == "__main__":
    unittest.main()
