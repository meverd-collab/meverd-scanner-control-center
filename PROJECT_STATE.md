# PROJECT_STATE

## Repository
- Repository: meverd-collab/meverd-scanner-control-center
- Default branch: main
- Purpose: independent orchestration layer for Ichimoku, SuperTrend, and Gold High Quality scanners.
- Strategy implementations remain in their source repositories.

## Implemented on main
- Manual-only GitHub Actions workflow: .github/workflows/control-center.yml
- Independent scanner enable/disable, exchange lists, and BUY/SELL/BOTH filters.
- Exchange validation against each scanner's currently supported set.
- Cross-repository workflow dispatch, run polling, and artifact download implementation.
- Consolidated Excel workbook generator with Run_Summary, Scanner_Status, Confirmed_Signals, and Recent_Signals.
- Offline unit tests for input validation, task planning, and direction detection.
- Live dispatch is guarded by confirm_live_scans=YES.
- External dispatch requires the repository secret MEVERD_SCANNER_DISPATCH_TOKEN.

## Source repository mapping
- Ichimoku: meverd-collab/meverd-ichimoku-binance-spot-scanner
- SuperTrend: meverd-collab/meverd-binance-spot-scanner
- Gold High Quality: meverd-collab/gold-high-quality-scanner

## Current limitations / validation still required
- No live or offline GitHub Actions run has been started from this repository yet.
- The fine-grained token secret must be configured before live orchestration can dispatch workflows.
- SuperTrend direction is filtered in the control-center report after the source workflow completes; its current multi-exchange workflow does not accept a direction input.
- Ichimoku direction is filtered in the control-center report after each source workflow completes.
- Gold direction is passed directly to the Gold source workflow.
- GitHub Actions manual forms do not provide true multi-tab checkbox selection; exchange choices are entered as comma-separated values.
- The cross-repository artifact parsing needs an offline Actions validation and then a controlled first live run before it should be considered production-validated.

## Safety
- No scheduled runs.
- No exchange credentials or private endpoints.
- No order placement or auto-trading.
- No source scanner repository is modified by this control center.
