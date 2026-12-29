"""Dispatch approved scanner workflows, collect their artifacts, and build one workbook."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .config import RunConfig, ScannerSelection, from_env
from .tabdeal_margin import fetch_margin_catalogue, classify_margin_symbol

ORG = "meverd-collab"
ICHIMOKU_REPO = f"{ORG}/meverd-ichimoku-binance-spot-scanner"
SUPERTREND_REPO = f"{ORG}/meverd-binance-spot-scanner"
GOLD_REPO = f"{ORG}/gold-high-quality-scanner"
API = "https://api.github.com"
OUTPUT = Path("output")

ICHIMOKU_WORKFLOWS = {
    "Binance": ("manual-scan.yml", {"scan_mode": "live", "symbol_list": "Tabdil List", "candle_limit": "2000"}),
    "Kifpool": ("kifpool-spot-full-universe.yml", {}),
    "Bit24": ("bit24-spot-full-universe.yml", {}),
    "Bitpin": ("bitpin-spot-full-universe.yml", {}),
    "Nobitex": ("nobitex-spot-full-universe.yml", {"mode": "live"}),
    "OMPFinex": ("ompfinex-spot-full-universe.yml", {"mode": "live"}),
    "Tabdeal": ("tabdeal-spot-full-universe.yml", {}),
    "Wallex": ("wallex-spot-full-universe.yml", {"mode": "live"}),
}
SUPERTREND_FLAGS = {
    "Binance": "scan_binance", "Kifpool": "scan_kifpool", "Bit24": "scan_bit24",
    "Bitpin": "scan_bitpin", "Nobitex": "scan_nobitex", "OMPFinex": "scan_ompfinex",
    "Tabdeal": "scan_tabdeal", "Wallex": "scan_wallex",
}
GOLD_FLAGS = {
    "Kifpool": "kifpool", "Bit24": "bit24", "Bitpin": "bitpin", "Nobitex": "nobitex",
    "OMPFinex": "ompfinex", "Tabdeal": "tabdeal", "Wallex": "wallex",
}


class GitHub:
    def __init__(self, token: str):
        self.token = token

    def request(self, method: str, path: str, body: dict | None = None) -> bytes:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            API + path, data=data, method=method,
            headers={"Authorization": f"Bearer {self.token}",
                     "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28",
                     "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:1200]
            raise RuntimeError(f"GitHub API {method} {path} returned {exc.code}: {detail}") from exc

    def dispatch(self, repo: str, workflow: str, inputs: dict[str, str]) -> None:
        self.request("POST", f"/repos/{repo}/actions/workflows/{workflow}/dispatches",
                     {"ref": "main", "inputs": inputs})

    def find_run(self, repo: str, workflow: str, since: float) -> dict | None:
        raw = self.request("GET", f"/repos/{repo}/actions/workflows/{workflow}/runs?branch=main&event=workflow_dispatch&per_page=20")
        runs = json.loads(raw).get("workflow_runs", [])
        candidates = [r for r in runs if r.get("created_at") and
                      datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")).timestamp() >= since - 30]
        return max(candidates, key=lambda r: r["id"]) if candidates else None

    def wait_for_run(self, repo: str, workflow: str, since: float) -> dict:
        deadline = time.time() + 180
        run = None
        while time.time() < deadline and run is None:
            run = self.find_run(repo, workflow, since)
            if run is None:
                time.sleep(5)
        if run is None:
            raise TimeoutError(f"Workflow run was not created: {repo}/{workflow}")
        run_id = run["id"]
        deadline = time.time() + 5 * 60 * 60 + 45 * 60
        while time.time() < deadline:
            raw = self.request("GET", f"/repos/{repo}/actions/runs/{run_id}")
            run = json.loads(raw)
            if run.get("status") == "completed":
                return run
            time.sleep(20)
        raise TimeoutError(f"Workflow run {run_id} did not complete within five hours and 45 minutes")

    def artifacts(self, repo: str, run_id: int) -> list[dict]:
        raw = self.request("GET", f"/repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100")
        return json.loads(raw).get("artifacts", [])

    def artifact_zip(self, repo: str, artifact_id: int) -> bytes:
        """Download an artifact without forwarding the GitHub token to storage hosts."""
        path = f"/repos/{repo}/actions/artifacts/{artifact_id}/zip"
        req = urllib.request.Request(
            API + path,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, request, response, code, message, headers, new_url):
                return None

        opener = urllib.request.build_opener(NoRedirect())
        try:
            with opener.open(req, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in {301, 302, 303, 307, 308}:
                detail = exc.read().decode("utf-8", "replace")[:1200]
                raise RuntimeError(
                    f"GitHub API GET {path} returned {exc.code}: {detail}"
                ) from exc
            location = exc.headers.get("Location")
            if not location:
                raise RuntimeError("GitHub artifact response had no redirect Location header") from exc

        # GitHub's redirect URL is a short-lived signed storage URL. It must
        # receive no GitHub Authorization header; the URL itself grants access.
        redirected = urllib.request.Request(location, headers={"Accept": "application/zip"})
        try:
            with urllib.request.urlopen(redirected, timeout=120) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:1200]
            raise RuntimeError(f"Artifact storage download returned {exc.code}: {detail}") from exc


def make_tasks(config: RunConfig) -> list[dict[str, Any]]:
    tasks = []
    if config.ichimoku.enabled:
        for exchange in config.ichimoku.exchanges:
            workflow, inputs = ICHIMOKU_WORKFLOWS[exchange]
            tasks.append({"scanner": "Ichimoku", "repo": ICHIMOKU_REPO,
                          "workflow": workflow, "inputs": inputs, "exchanges": [exchange],
                          "direction": config.ichimoku.direction})
    if config.supertrend.enabled:
        inputs = {flag: str(exchange in config.supertrend.exchanges).lower()
                  for exchange, flag in SUPERTREND_FLAGS.items()}
        inputs.update({"confirm_live_scan": "YES", "sl_mode": "supertrend_level_entry"})
        tasks.append({"scanner": "SuperTrend", "repo": SUPERTREND_REPO,
                      "workflow": "multi-exchange-supertrend.yml", "inputs": inputs,
                      "exchanges": list(config.supertrend.exchanges),
                      "direction": config.supertrend.direction})
    if config.gold.enabled:
        inputs = {flag: str(exchange in config.gold.exchanges).lower()
                  for exchange, flag in GOLD_FLAGS.items()}
        inputs["direction"] = config.gold.direction
        tasks.append({"scanner": "Gold High Quality", "repo": GOLD_REPO,
                      "workflow": "gold-high-quality-multi-exchange.yml", "inputs": inputs,
                      "exchanges": list(config.gold.exchanges),
                      "direction": config.gold.direction})
    return tasks


def _safe_extract(data: bytes, root: Path) -> list[Path]:
    found = []
    with zipfile.ZipFile(BytesIO(data)) as archive:
        for info in archive.infolist():
            target = (root / info.filename).resolve()
            if root.resolve() not in target.parents and target != root.resolve():
                raise ValueError("Artifact contains an unsafe path")
        archive.extractall(root)
    found.extend(root.rglob("*.xlsx"))
    return found


def _direction(row: dict[str, Any]) -> str:
    for key, value in row.items():
        if str(key).strip().lower() in {"direction", "side", "signal_direction"} and value is not None:
            val = str(value).strip().upper()
            if val in {"BUY", "SELL"}:
                return val
    category = " ".join(str(v) for k, v in row.items() if "category" in str(k).lower() or "signal" in str(k).lower())
    if "SELL" in category.upper():
        return "SELL"
    if "BUY" in category.upper():
        return "BUY"
    return ""


def _rows_from_sheet(path: Path, sheet: str, scanner: str, exchange_hint: str,
                     direction_filter: str, margin_catalogue: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet not in wb.sheetnames:
            return []
        it = wb[sheet].iter_rows(values_only=True)
        headers = next(it, None)
        if not headers:
            return []
        names = [str(x) if x is not None else f"column_{i+1}" for i, x in enumerate(headers)]
        output = []
        for values in it:
            if not values or not any(v is not None for v in values):
                continue
            row = dict(zip(names, values))
            side = _direction(row)
            if direction_filter != "BOTH" and side and side != direction_filter:
                continue
            exchange = next((str(v) for k, v in row.items()
                             if str(k).strip().lower() in {"source_exchange", "exchange"} and v), exchange_hint)
            cleaned = {k: v for k, v in row.items() if k not in {"Source_Exchange", "source_exchange"}}
            symbol_value = next((v for k, v in row.items()
                                 if str(k).strip().lower() in {
                                     "symbol", "pair", "bitpin_symbol", "bit24_symbol",
                                     "trading_pair", "market"
                                 } and v), "")
            cleaned["Margin_Status"] = classify_margin_symbol(symbol_value, margin_catalogue or {})
            output.append({"Scanner": scanner, "Exchange": exchange, **cleaned})
        return output
    finally:
        wb.close()


def _dedupe(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen, result = set(), []
    for row in rows:
        key = (row.get("Scanner"), row.get("Exchange"),
               row.get("Symbol") or row.get("Pair") or row.get("Bitpin_Symbol") or row.get("Bit24_Symbol"),
               _direction(row), row.get("Signal_Time_UTC") or row.get("signal_time_utc") or row.get("Signal_Time"))
        if key in seen:
            continue
        seen.add(key); result.append(row)
    return result


def _write_sheet(ws, rows: list[dict[str, Any]]) -> None:
    columns = ["Scanner", "Exchange"]
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    # Keep the leverage classification directly beside the symbol identifier.
    symbol_column = next((name for name in (
        "Symbol", "symbol", "Pair", "pair", "Bitpin_Symbol", "Bit24_Symbol",
        "trading_pair", "market"
    ) if name in columns), None)
    if "Margin_Status" in columns:
        columns.remove("Margin_Status")
        if symbol_column:
            columns.insert(columns.index(symbol_column) + 1, "Margin_Status")
        else:
            columns.append("Margin_Status")
    ws.append(columns)
    for row in rows:
        ws.append([row.get(k) for k in columns])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    ws.row_dimensions[1].height = 30
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="243B53")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        ws.column_dimensions[letter].width = min(40, max(12, max(
            (len(str(c.value)) if c.value is not None else 0) for c in col[:250]) + 2))


def _task_status(run: dict | None, workbook_count: int, failures: list[str]) -> str:
    if workbook_count == 0:
        return "FAILED"
    if not run or run.get("conclusion") != "success" or failures:
        return "PARTIAL"
    return "SUCCESS"


def _overall_status(task_results: list[dict[str, Any]], usable_workbooks: int) -> str:
    if not task_results or usable_workbooks == 0:
        return "FAILED"
    if any(item.get("status") != "SUCCESS" for item in task_results):
        return "PARTIAL"
    return "COMPLETE"


def _as_int(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _workbook_health(path: Path, exchange_hint: str) -> dict[str, dict[str, Any]]:
    """Read per-exchange status and symbol-level diagnostics when source reports expose them."""
    result: dict[str, dict[str, Any]] = {}

    def bucket(exchange: str) -> dict[str, Any]:
        return result.setdefault(exchange.strip().lower(), {
            "exchange": exchange, "source_status": "", "errors": 0,
            "diagnostic_total": 0, "diagnostic_analyzed": 0,
            "diagnostic_skipped": 0, "diagnostic_statuses": {},
            "evidence": [],
        })

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        if "Exchange_Status" in wb.sheetnames:
            ws = wb["Exchange_Status"]
            rows = ws.iter_rows(values_only=True)
            headers = next(rows, ())
            for values in rows:
                row = dict(zip([str(x) for x in headers], values))
                exchange = row.get("Source_Exchange") or row.get("Exchange") or exchange_hint
                if not exchange:
                    continue
                item = bucket(str(exchange))
                status = str(row.get("Status") or "").strip().upper()
                if status:
                    item["source_status"] = status
                errors = _as_int(row.get("Errors"))
                if errors is None:
                    errors = 0
                if row.get("Error") and errors == 0:
                    errors = 1
                item["errors"] += errors
                item["evidence"].append(
                    f"Exchange_Status={status or 'unspecified'}; errors={errors}"
                )

        if "Scan_Diagnostics" in wb.sheetnames:
            ws = wb["Scan_Diagnostics"]
            rows = ws.iter_rows(values_only=True)
            headers = next(rows, ())
            for values in rows:
                row = dict(zip([str(x) for x in headers], values))
                exchange = (
                    row.get("Source_Exchange") or row.get("Exchange") or exchange_hint
                )
                if not exchange:
                    continue
                item = bucket(str(exchange))
                status = str(row.get("Scan_Status") or "").strip().upper()
                if not status:
                    continue
                item["diagnostic_total"] += 1
                item["diagnostic_statuses"][status] = (
                    item["diagnostic_statuses"].get(status, 0) + 1
                )
                if status == "ANALYZED":
                    item["diagnostic_analyzed"] += 1
                else:
                    item["diagnostic_skipped"] += 1
                if status in {"ERROR", "FAILED", "API_ERROR", "HISTORY_ERROR"}:
                    item["errors"] += 1
    finally:
        wb.close()
    return result


def _exchange_status(health: dict[str, Any] | None, run: dict | None,
                     workbook_count: int, failures: list[str]) -> tuple[str, str]:
    if workbook_count == 0:
        return "FAILED", "No usable source workbook was parsed."
    if health is None:
        return "UNVERIFIED", "No per-exchange status or symbol diagnostics were present."
    notes = list(health.get("evidence", []))
    source_status = health.get("source_status", "")
    if source_status and source_status not in {"SUCCESS", "COMPLETED", "OK"}:
        notes.append(f"source status={source_status}")
    if health.get("errors", 0):
        notes.append(f"data/API errors={health['errors']}")
    skipped = health.get("diagnostic_skipped", 0)
    total = health.get("diagnostic_total", 0)
    if total:
        notes.append(
            f"symbol diagnostics: analyzed={health.get('diagnostic_analyzed', 0)}, "
            f"not_analyzed={skipped}, total={total}"
        )
    if skipped or health.get("errors", 0) or (
        source_status and source_status not in {"SUCCESS", "COMPLETED", "OK"}
    ):
        return "PARTIAL", "; ".join(notes)
    if run and run.get("conclusion") != "success":
        notes.append(f"workflow conclusion={run.get('conclusion')}")
        return "PARTIAL", "; ".join(notes)
    if not total:
        return "UNVERIFIED", "; ".join(
            notes + ["No symbol-level Scan_Diagnostics rows; coverage cannot be verified."]
        )
    if failures:
        return "PARTIAL", "; ".join(notes + failures)
    return "SUCCESS", "; ".join(notes) or "Exchange-level checks passed."


def collect_and_report(api: GitHub, task_results: list[dict[str, Any]],
                       margin_catalogue: dict[str, Any] | None = None) -> tuple[Path, str]:
    """Build a workbook despite isolated run/artifact failures and expose exchange health."""
    OUTPUT.mkdir(exist_ok=True)
    confirmed: list[dict[str, Any]] = []
    recent: list[dict[str, Any]] = []
    status_rows: list[dict[str, Any]] = []
    usable_workbooks = 0
    exchange_statuses: list[str] = []
    task_statuses: list[str] = []

    with TemporaryDirectory(prefix="meverd-control-") as tmp:
        root = Path(tmp)
        for index, item in enumerate(task_results):
            task = item["task"]
            run = item.get("run")
            scanner, repo = task["scanner"], task["repo"]
            failures = list(item.get("failures", []))
            artifact_names: list[str] = []
            workbook_count = 0
            health_by_exchange: dict[str, dict[str, Any]] = {}

            if run:
                try:
                    artifacts = api.artifacts(repo, run["id"])
                except Exception as exc:
                    artifacts = []
                    failures.append(f"Artifact listing failed: {type(exc).__name__}: {exc}")
            else:
                artifacts = []
                failures.append("No workflow run was created or retrieved.")

            for artifact in artifacts:
                if artifact.get("expired"):
                    failures.append(f"Artifact expired: {artifact.get('name', artifact.get('id'))}")
                    continue
                artifact_name = artifact.get("name", "")
                artifact_names.append(artifact_name)
                try:
                    archive = api.artifact_zip(repo, artifact["id"])
                    files = _safe_extract(
                        archive, root / f"{index}_{scanner.replace(' ', '_')}_{artifact['id']}"
                    )
                except Exception as exc:
                    failures.append(
                        f"Artifact {artifact_name or artifact.get('id')} download/extract failed: "
                        f"{type(exc).__name__}: {exc}"
                    )
                    continue

                xlsx_files = [file for file in files if file.suffix.lower() == ".xlsx"]
                if not xlsx_files:
                    failures.append(f"Artifact {artifact_name or artifact.get('id')} contained no Excel workbook.")
                    continue

                for file in xlsx_files:
                    try:
                        check = load_workbook(file, read_only=True, data_only=True)
                        try:
                            available_sheets = set(check.sheetnames)
                        finally:
                            check.close()
                        signal_sheets = available_sheets.intersection(
                            {"Qualified_Signals", "Confirmed_Signals", "Recent_Signals"}
                        )
                        if not signal_sheets:
                            raise ValueError(
                                "Workbook has none of the expected signal sheets "
                                "(Qualified_Signals, Confirmed_Signals, Recent_Signals)"
                            )

                        workbook_count += 1
                        usable_workbooks += 1
                        exchange_hint = task["exchanges"][0] if len(task["exchanges"]) == 1 else ""
                        normalized_filename = file.name.lower().replace(" ", "").replace("-", "").replace("_", "")
                        file_exchange_hint = next((
                            exchange for exchange in task["exchanges"]
                            if exchange.lower().replace(" ", "") in normalized_filename
                        ), exchange_hint)
                        for exchange, health in _workbook_health(file, file_exchange_hint).items():
                            existing = health_by_exchange.setdefault(exchange, {
                                "exchange": health["exchange"], "source_status": "",
                                "errors": 0, "diagnostic_total": 0, "diagnostic_analyzed": 0,
                                "diagnostic_skipped": 0, "diagnostic_statuses": {}, "evidence": [],
                            })
                            if health["source_status"]:
                                existing["source_status"] = health["source_status"]
                            for key in ("errors", "diagnostic_total", "diagnostic_analyzed", "diagnostic_skipped"):
                                existing[key] += health[key]
                            for key, count in health["diagnostic_statuses"].items():
                                existing["diagnostic_statuses"][key] = (
                                    existing["diagnostic_statuses"].get(key, 0) + count
                                )
                            existing["evidence"].extend(health["evidence"])

                        for sheet in ("Qualified_Signals", "Confirmed_Signals"):
                            if sheet in available_sheets:
                                confirmed.extend(_rows_from_sheet(
                                    file, sheet, scanner, file_exchange_hint, task["direction"], margin_catalogue
                                ))
                        if "Recent_Signals" in available_sheets:
                            recent.extend(_rows_from_sheet(
                                file, "Recent_Signals", scanner, file_exchange_hint, task["direction"], margin_catalogue
                            ))
                    except Exception as exc:
                        failures.append(
                            f"Workbook {file.name} could not be parsed: {type(exc).__name__}: {exc}"
                        )

            if not artifacts:
                failures.append("No non-expired source artifacts were found.")

            current_exchange_statuses = []
            for exchange in task["exchanges"]:
                health = health_by_exchange.get(exchange.strip().lower())
                state, details = _exchange_status(health, run, workbook_count, failures)
                current_exchange_statuses.append(state)
                exchange_statuses.append(state)
                health = health or {}
                status_rows.append({
                    "Scanner": scanner,
                    "Exchange": exchange,
                    "Direction_Filter": task["direction"],
                    "Workflow": task["workflow"],
                    "Run_ID": (run or {}).get("id", ""),
                    "Run_Status": (run or {}).get("conclusion") or (run or {}).get("status") or "NOT_CREATED",
                    "Exchange_Status": state,
                    "Status_Scope": "exchange-level" if health else "unverified",
                    "Diagnostic_Analyzed": health.get("diagnostic_analyzed", ""),
                    "Diagnostic_Not_Analyzed": health.get("diagnostic_skipped", ""),
                    "Diagnostic_Total": health.get("diagnostic_total", ""),
                    "Data_Errors": health.get("errors", ""),
                    "Artifacts": ", ".join(x for x in artifact_names if x),
                    "Failure_Details": " | ".join(x for x in (details, *failures) if x),
                    "Run_URL": (run or {}).get("html_url", ""),
                })
            if not current_exchange_statuses:
                task_status = "FAILED" if workbook_count == 0 else "UNVERIFIED"
            elif all(x == "SUCCESS" for x in current_exchange_statuses) and not failures:
                task_status = "SUCCESS"
            elif all(x == "FAILED" for x in current_exchange_statuses):
                task_status = "FAILED"
            else:
                task_status = "PARTIAL"
            task_statuses.append(task_status)

    confirmed = _dedupe(confirmed)
    recent = _dedupe(recent)
    if not task_results or usable_workbooks == 0:
        overall = "FAILED"
    elif all(x == "SUCCESS" for x in task_statuses) and all(
        x == "SUCCESS" for x in exchange_statuses
    ):
        overall = "COMPLETE"
    else:
        overall = "PARTIAL"

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    destination = OUTPUT / f"MEVERD_Scanner_Control_Center_{stamp}.xlsx"
    wb = Workbook()
    summary = wb.active
    summary.title = "Run_Summary"
    summary.append(["Metric", "Value"])
    summary_rows = [
        ("overall_status", overall),
        ("generated_at_utc", datetime.now(timezone.utc).isoformat()),
        ("selected_scanners", ", ".join(dict.fromkeys(
            x["task"]["scanner"] for x in task_results
        ))),
        ("selected_workflow_tasks", len(task_results)),
        ("successful_tasks", sum(x == "SUCCESS" for x in task_statuses)),
        ("partial_or_unverified_tasks", sum(x in {"PARTIAL", "UNVERIFIED"} for x in task_statuses)),
        ("failed_tasks", sum(x == "FAILED" for x in task_statuses)),
        ("successful_exchanges", sum(x == "SUCCESS" for x in exchange_statuses)),
        ("partial_exchanges", sum(x == "PARTIAL" for x in exchange_statuses)),
        ("failed_or_unverified_exchanges", sum(x in {"FAILED", "UNVERIFIED"} for x in exchange_statuses)),
        ("usable_source_workbooks", usable_workbooks),
        ("confirmed_signal_rows", len(confirmed)),
        ("recent_signal_rows", len(recent)),
        ("read_only_public_market_data", True),
        ("private_exchange_endpoints", False),
        ("orders_placed", False),
        ("fees_spread_slippage_included", False),
        ("tabdeal_margin_catalogue_status", "SUCCESS" if margin_catalogue and margin_catalogue.get("available") else "UNAVAILABLE"),
        ("tabdeal_margin_catalogue_symbols", (margin_catalogue or {}).get("unique_symbols", 0)),
        ("tabdeal_margin_catalogue_fetched_at_utc", (margin_catalogue or {}).get("fetched_at_utc", "")),
        ("tabdeal_margin_catalogue_error", (margin_catalogue or {}).get("error", "")),
    ]
    for row in summary_rows:
        summary.append(list(row))

    status = wb.create_sheet("Scanner_Status")
    status.append([
        "Scanner", "Exchange", "Direction_Filter", "Workflow", "Run_ID",
        "Run_Status", "Exchange_Status", "Status_Scope", "Diagnostic_Analyzed",
        "Diagnostic_Not_Analyzed", "Diagnostic_Total", "Data_Errors",
        "Artifacts", "Failure_Details", "Run_URL",
    ])
    for row in status_rows:
        status.append([row[k] for k in (
            "Scanner", "Exchange", "Direction_Filter", "Workflow", "Run_ID",
            "Run_Status", "Exchange_Status", "Status_Scope", "Diagnostic_Analyzed",
            "Diagnostic_Not_Analyzed", "Diagnostic_Total", "Data_Errors",
            "Artifacts", "Failure_Details", "Run_URL",
        )])
    _write_sheet(wb.create_sheet("Confirmed_Signals"), confirmed)
    _write_sheet(wb.create_sheet("Recent_Signals"), recent)
    margin_ws = wb.create_sheet("Tabdeal_Margin_Catalogue")
    margin_ws.append(["Symbol_Key", "Tabdeal_Symbol", "Base_Borrowable", "Quote_Borrowable", "Max_Leverage"])
    if margin_catalogue and margin_catalogue.get("available"):
        for key, item in sorted(margin_catalogue.get("symbols", {}).items()):
            margin_ws.append([key, item.get("tabdealSymbol"), item.get("baseBorrowable"),
                              item.get("quoteBorrowable"), item.get("maxLeverage")])
    else:
        margin_ws.append(["UNAVAILABLE", "", "", "", (margin_catalogue or {}).get("error", "Not fetched")])
    margin_ws.freeze_panes = "A2"
    margin_ws.auto_filter.ref = margin_ws.dimensions
    for cell in margin_ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="243B53")
    for ws in wb.worksheets:
        if ws.max_row == 1:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
    wb.save(destination)
    return destination, overall

def main() -> None:
    config = from_env()
    print(json.dumps({"preflight": "passed", "preflight_only": config.preflight_only,
                      "selections": {name: {"enabled": getattr(config, name).enabled,
                          "exchanges": getattr(config, name).exchanges,
                          "direction": getattr(config, name).direction}
                          for name in ("ichimoku", "supertrend", "gold")}},
                     ensure_ascii=False), flush=True)
    if config.preflight_only:
        print("Offline preflight only. No external workflow was dispatched and no exchange API was contacted.")
        return
    token = os.environ.get("MEVERD_SCANNER_DISPATCH_TOKEN", "")
    if not token:
        raise RuntimeError("Missing repository secret MEVERD_SCANNER_DISPATCH_TOKEN. See README for setup.")

    api = GitHub(token)
    # Fetch the public Tabdeal margin market catalogue once for the whole report.
    # An API outage must not stop the scanners; rows will be marked UNVERIFIED.
    margin_catalogue = fetch_margin_catalogue()
    print(json.dumps({
        "tabdeal_margin_catalogue": "SUCCESS" if margin_catalogue.get("available") else "UNAVAILABLE",
        "unique_margin_symbols": margin_catalogue.get("unique_symbols", 0),
        "fetched_at_utc": margin_catalogue.get("fetched_at_utc"),
        "error": margin_catalogue.get("error", ""),
    }, ensure_ascii=False), flush=True)
    tasks = make_tasks(config)
    task_results: list[dict[str, Any]] = []
    dispatch_times: dict[int, float] = {}

    # Dispatch independently: one failed dispatch must not prevent other scanners from running.
    for index, task in enumerate(tasks):
        try:
            started = time.time()
            api.dispatch(task["repo"], task["workflow"], task["inputs"])
            dispatch_times[index] = started
            task_results.append({"task": task, "run": None, "failures": []})
            print(
                f"Dispatched {task['scanner']} / {', '.join(task['exchanges'])} "
                f"({task['workflow']})", flush=True
            )
        except Exception as exc:
            task_results.append({
                "task": task, "run": None,
                "failures": [f"Workflow dispatch failed: {type(exc).__name__}: {exc}"],
            })
            print(f"Dispatch failed for {task['scanner']}: {exc}", flush=True)

    # Wait independently: a timeout or failed run does not discard other completed results.
    for index, item in enumerate(task_results):
        if index not in dispatch_times:
            continue
        task = item["task"]
        try:
            run = api.wait_for_run(task["repo"], task["workflow"], dispatch_times[index])
            item["run"] = run
            print(
                f"Completed {task['scanner']} run {run.get('id')}: "
                f"{run.get('conclusion') or run.get('status')}", flush=True
            )
            if run.get("conclusion") != "success":
                item["failures"].append(
                    f"Source workflow concluded: {run.get('conclusion') or run.get('status')}"
                )
        except Exception as exc:
            item["failures"].append(f"Workflow wait failed: {type(exc).__name__}: {exc}")
            print(f"Could not collect run for {task['scanner']}: {exc}", flush=True)

    report, overall = collect_and_report(api, task_results, margin_catalogue)
    print(f"Control-center workbook: {report}", flush=True)
    print(f"OVERALL_REPORT_STATUS={overall}", flush=True)
    if overall == "PARTIAL":
        raise RuntimeError(
            "A PARTIAL report was generated. The workflow is marked failed intentionally "
            "so incomplete coverage is not mistaken for a complete scan; the always-run "
            "upload step will preserve the workbook artifact."
        )
    if overall == "FAILED":
        raise RuntimeError("No usable source workbook was collected; the status workbook is marked FAILED.")


if __name__ == "__main__":
    main()
