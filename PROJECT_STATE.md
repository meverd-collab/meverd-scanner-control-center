# PROJECT_STATE

## Repository
- Repository: meverd-collab/meverd-scanner-control-center
- Default branch: main
- Working branch for partial-report resilience: fix/partial-report-resilience
- Purpose: independent orchestration layer for Ichimoku, SuperTrend, and Gold High Quality scanners.
- Strategy implementations remain in their source repositories.

## Implemented on main (verified)
- Manual-only GitHub Actions workflow: .github/workflows/control-center.yml
- Independent scanner enable/disable, exchange lists, and BUY/SELL/BOTH filters.
- Exchange validation against each scanner's currently supported set.
- Cross-repository workflow dispatch, run polling, and artifact download implementation.
- Consolidated Excel workbook generator with Run_Summary, Scanner_Status, Confirmed_Signals, and Recent_Signals.
- Offline unit tests for input validation, task planning, direction detection, and artifact redirect security.
- Live dispatch uses the repository secret MEVERD_SCANNER_DISPATCH_TOKEN.
- A successful live control-center run was completed on 2026-12-26 (run 51997018942); 11 offline tests passed and the workbook artifact was uploaded.

## Changes proposed in fix/partial-report-resilience
- Dispatch, wait, artifact listing, artifact download, extraction, and workbook parsing are isolated per scanner task so one failure does not discard other usable results.
- Source Exchange_Status and Scan_Diagnostics sheets are read to determine per-exchange coverage.
- Run_Summary reports COMPLETE, PARTIAL, or FAILED.
- Scanner_Status includes per-exchange status, analyzed/not-analyzed diagnostic counts, data errors, artifact names, and failure details.
- A PARTIAL report is still uploaded, while the GitHub Actions run is intentionally marked failed to avoid a green success signal for incomplete coverage.
- Unit tests cover exchange-level diagnostic classification and partial-report status behavior.

## Source repository mapping
- Ichimoku: meverd-collab/meverd-ichimoku-binance-spot-scanner
- SuperTrend: meverd-collab/meverd-binance-spot-scanner
- Gold High Quality: meverd-collab/gold-high-quality-scanner

## Validation still required
- The resilience branch has not yet been executed in GitHub Actions; its new tests are authored but not yet run.
- A controlled manual test must verify one exchange failure, one artifact download failure, and one incomplete diagnostic set, while confirming that the workbook is still uploaded and marked PARTIAL.
- Only after this behavior is validated should daily scheduling be considered.

## Safety
- No scheduled runs are configured.
- No exchange credentials or private endpoints are used by the control center.
- No order placement or auto-trading occurs.
- No source scanner repository is modified by this control center.
