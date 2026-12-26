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
                     direction_filter: str) -> list[dict[str, Any]]:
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


def collect_and_report(api: GitHub, tasks: list[dict[str, Any]], runs: list[dict[str, Any]]) -> Path:
    OUTPUT.mkdir(exist_ok=True)
    confirmed: list[dict[str, Any]] = []
    recent: list[dict[str, Any]] = []
    status_rows = []
    with TemporaryDirectory(prefix="meverd-control-") as tmp:
        root = Path(tmp)
        for task, run in zip(tasks, runs):
            scanner, repo = task["scanner"], task["repo"]
            artifacts = api.artifacts(repo, run["id"])
            artifact_names = []
            for artifact in artifacts:
                if artifact.get("expired"):
                    continue
                artifact_names.append(artifact.get("name", ""))
                files = _safe_extract(api.artifact_zip(repo, artifact["id"]),
                                      root / f"{scanner.replace(' ', '_')}_{artifact['id']}")
                for file in files:
                    low = file.name.lower()
                    if not low.endswith(".xlsx"):
                        continue
                    for sheet in ("Qualified_Signals", "Confirmed_Signals"):
                        confirmed.extend(_rows_from_sheet(file, sheet, scanner,
                            task["exchanges"][0] if len(task["exchanges"]) == 1 else "",
                            task["direction"]))
                    recent.extend(_rows_from_sheet(file, "Recent_Signals", scanner,
                        task["exchanges"][0] if len(task["exchanges"]) == 1 else "",
                        task["direction"]))
            for exchange in task["exchanges"]:
                status_rows.append({
                    "Scanner": scanner, "Exchange": exchange,
                    "Direction_Filter": task["direction"], "Workflow": task["workflow"],
                    "Run_ID": run["id"], "Run_Status": run.get("conclusion") or run.get("status"),
                    "Status_Scope": "workflow-level", "Run_URL": run.get("html_url"),
                    "Artifacts": ", ".join(x for x in artifact_names if x),
                })

    confirmed = _dedupe(confirmed)
    recent = _dedupe(recent)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    destination = OUTPUT / f"MEVERD_Scanner_Control_Center_{stamp}.xlsx"
    wb = Workbook()
    summary = wb.active
    summary.title = "Run_Summary"
    summary.append(["Metric", "Value"])
    summary_rows = [
        ("generated_at_utc", datetime.now(timezone.utc).isoformat()),
        ("selected_scanners", ", ".join(dict.fromkeys(t["scanner"] for t in tasks))),
        ("selected_workflow_tasks", len(tasks)),
        ("confirmed_signal_rows", len(confirmed)), ("recent_signal_rows", len(recent)),
        ("read_only_public_market_data", True), ("private_exchange_endpoints", False),
        ("orders_placed", False), ("fees_spread_slippage_included", False),
    ]
    for row in summary_rows: summary.append(list(row))
    status = wb.create_sheet("Scanner_Status")
    status.append(["Scanner", "Exchange", "Direction_Filter", "Workflow", "Run_ID", "Run_Status", "Status_Scope", "Run_URL", "Artifacts"])
    for row in status_rows:
        status.append([row[k] for k in ("Scanner","Exchange","Direction_Filter","Workflow","Run_ID","Run_Status","Status_Scope","Run_URL","Artifacts")])
    _write_sheet(wb.create_sheet("Confirmed_Signals"), confirmed)
    _write_sheet(wb.create_sheet("Recent_Signals"), recent)
    for ws in wb.worksheets:
        if ws.max_row == 1:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
    wb.save(destination)
    return destination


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
    tasks = make_tasks(config)
    dispatch_times = []
    for task in tasks:
        started = time.time()
        api.dispatch(task["repo"], task["workflow"], task["inputs"])
        dispatch_times.append(started)
        print(f"Dispatched {task['scanner']} / {', '.join(task['exchanges'])} ({task['workflow']})", flush=True)
    runs = []
    for task, started in zip(tasks, dispatch_times):
        run = api.wait_for_run(task["repo"], task["workflow"], started)
        runs.append(run)
        print(f"Completed {task['scanner']} run {run['id']}: {run.get('conclusion')}", flush=True)
    report = collect_and_report(api, tasks, runs)
    print(f"Control-center workbook: {report}", flush=True)
    if any(run.get("conclusion") != "success" for run in runs):
        raise RuntimeError("One or more scanner workflows did not succeed; inspect Scanner_Status and source run links.")


if __name__ == "__main__":
    main()
