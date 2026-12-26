# MEVERD Scanner Control Center

A standalone, manual-only orchestrator for three independent MEVERD signal scanners:
1. Ichimoku
2. SuperTrend
3. Gold High Quality

The control center does not reimplement or modify strategy calculations. It dispatches existing source-repository workflows, collects their Excel artifacts, applies each scanner's BUY/SELL/BOTH output filter, and builds one consolidated workbook.

## Current exchange coverage

| Scanner repository | Supported exchanges |
|---|---|
| Ichimoku | Binance, Kifpool, Bit24, Bitpin, Nobitex, OMPFinex, Tabdeal, Wallex |
| SuperTrend | Binance, Kifpool, Bit24, Bitpin, Nobitex, OMPFinex, Tabdeal, Wallex |
| Gold High Quality | Kifpool, Bit24, Bitpin, Nobitex, OMPFinex, Tabdeal, Wallex |

Ramzinex is excluded: the current Ichimoku main branch has no corresponding Python adapter, and it is not present in the SuperTrend or Gold supported sets.

### Strategy-specific notes

- Ichimoku: selected Iranian exchanges run through their individual full-universe workflows. Binance uses the existing manual Binance workflow and its Tabdil List universe with 2,000 daily candles. Direction selection filters consolidated output; the source scanner still calculates its native categories.
- SuperTrend: selected exchanges are passed to the existing multi-exchange workflow. Direction selection filters consolidated output after the source run, because the current multi-exchange workflow does not expose a direction input.
- Gold High Quality: selected exchanges and BUY/SELL/BOTH are passed directly to the existing Gold workflow.

## Run from GitHub Actions

Open Actions → MEVERD Scanner Control Center → Run workflow.

1. Select the source repositories with the three independent checkboxes:
   - Run Ichimoku
   - Run SuperTrend
   - Run Gold High Quality
2. For each selected repository, enter its exchanges as a comma-separated list in that repository's own field. Example: `Wallex,Tabdeal`.
3. Leave the exchange field empty for every repository whose checkbox is off.
4. Choose one shared direction for Ichimoku + SuperTrend, and a separate direction for Gold High Quality.

Only checked repositories are dispatched. A checked repository must have at least one supported exchange. Unsupported exchange names, duplicate names, or exchanges entered for an unchecked repository fail validation before any source workflow is dispatched.

GitHub Actions permits at most 25 workflow_dispatch inputs and does not provide a native multi-select input. The redesigned form uses eight inputs (three repository checkboxes, three independent exchange-list fields, and two direction choices) while preserving independent selection of each scanner and its exchanges.

Clicking **Run workflow** is the explicit authorization for the selected live scans. The workflow first runs offline tests and selection validation, then dispatches only the selected repositories and exchanges.

## One-time GitHub token setup for live orchestration

Live orchestration requires a fine-grained Personal Access Token stored as a repository Actions secret:

1. Create a fine-grained token restricted to these repositories:
   - meverd-ichimoku-binance-spot-scanner
   - meverd-binance-spot-scanner
   - gold-high-quality-scanner
2. Grant Actions: Read and write and Contents: Read-only on those repositories.
3. In this repository open Settings → Secrets and variables → Actions → New repository secret.
4. Name it exactly MEVERD_SCANNER_DISPATCH_TOKEN and paste the token value.

The token is used only by the control-center workflow to dispatch existing workflows, read run status, and download their artifacts. It is not sent to exchange APIs and is never written to the report.

If the secret is missing, a live request fails before any source workflow is dispatched.

## Consolidated Excel output

The report contains:
- Run_Summary: overall status (COMPLETE / PARTIAL / FAILED), execution metadata, selected scanners, exchange/task counts, and signal totals.
- Scanner_Status: one row per selected scanner/exchange, source run ID, exchange status, diagnostic coverage, error counts, artifact names, and failure details.
- Confirmed_Signals: qualified/confirmed signals from the selected scanners.
- Recent_Signals: recent signals from the selected scanners.

### Report completeness rules
- COMPLETE: every selected exchange has a usable report, reports a successful exchange status, and all listed symbol diagnostics are ANALYZED.
- PARTIAL: at least one usable report exists, but an exchange failed or is unverified, an artifact/workbook could not be collected or parsed, source errors occurred, or any selected exchange has symbols not analyzed (for example, insufficient history or no current candle).
- FAILED: no usable source workbook could be collected. A FAILED status workbook is still generated when possible.

A PARTIAL report is still uploaded, but the GitHub Actions run is intentionally marked failed (red) so it cannot be confused with a complete scan. Open the run's Artifacts section to download the workbook. A zero-signal result is not itself a failure if all selected data passed the completeness checks.

Both signal sheets include Scanner and Exchange columns. The workbook is uploaded as a GitHub Actions artifact for 30 days.

## Safety and execution boundaries

- No schedule is configured; the control center is manual-only.
- The user must manually click Run workflow; that explicit launch authorizes the checked live scans. The workflow completes offline validation before dispatching selected source workflows.
- Source scanners continue to use their existing public market-data workflows.
- No private exchange endpoints, order placement, or automatic trading are used.
- Fees, spread, slippage, and execution effects are not added by the control center.
- A successful workflow run confirms execution/report generation, not profitability or strategy equivalence.
- The control center does not edit the three source repositories.

## Local offline validation

Run: python -m pip install -r requirements.txt
Then: PYTHONPATH=src python -m unittest discover -s tests -v
