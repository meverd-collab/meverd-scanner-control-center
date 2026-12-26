# PROJECT_STATE

## Repository
- Repository: meverd-collab/meverd-scanner-control-center
- Default branch: main
- Purpose: independent orchestration layer for Ichimoku, SuperTrend, and Gold High Quality scanners.
- Strategy implementations remain in their source repositories.

## Implemented on main
- Manual workflow inputs allow independent scanner selection, exchange selection, and BUY/SELL/BOTH direction filters.
- Scheduled workflow is active in `.github/workflows/control-center.yml` with cron `30 0 * * *` (04:00 Asia/Tehran).
- Scheduled defaults enable all three scanners and use BOTH direction:
  - Ichimoku: Binance, Kifpool, Bit24, Bitpin, Nobitex, OMPFinex, Tabdeal, Wallex.
  - SuperTrend: Binance, Kifpool, Bit24, Bitpin, Nobitex, OMPFinex, Tabdeal, Wallex.
  - Gold High Quality: Kifpool, Bit24, Bitpin, Nobitex, OMPFinex, Tabdeal, Wallex.
- Gold High Quality does not currently support Binance.
- Cross-repository workflow dispatch, run polling, and artifact download implementation.
- Consolidated Excel workbook generator with Run_Summary, Scanner_Status, Confirmed_Signals, and Recent_Signals.
- Per-task failure isolation and partial-report generation are merged on main.
- A PARTIAL report is uploaded when usable source data exists, while the Actions run is marked failed to avoid presenting incomplete coverage as full success.
- Missing source diagnostics are classified as UNVERIFIED rather than assumed complete.
- Offline tests cover configuration validation, task planning, artifact redirect handling, and partial-report behavior.
- Live dispatch uses the repository secret MEVERD_SCANNER_DISPATCH_TOKEN.
- A successful live control-center run was completed on 2026-12-26 (run 51997018942) before the resilience merge; its workbook artifact was uploaded.
- Consolidated Excel artifacts are retained for 10 days.

## Source repository mapping
- Ichimoku: meverd-collab/meverd-ichimoku-binance-spot-scanner
- SuperTrend: meverd-collab/meverd-binance-spot-scanner
- Gold High Quality: meverd-collab/gold-high-quality-scanner

## Validation and operational caveats
- The scheduled workflow is configured and active, but its first scheduled live execution has not yet been observed.
- No live post-merge test has yet verified a real exchange or artifact failure while preserving a PARTIAL workbook.
- GitHub Actions scheduled starts can be delayed; 04:00 Tehran is the configured target, not a guaranteed exact start time.
- The latest known successful live run before resilience changes took about 5 minutes 20 seconds; all-exchange scheduled runs may take substantially longer.
- GitHub Actions concurrency prevents overlapping runs in this workflow group; a long-running previous run can delay a subsequent scheduled run.

## Safety
- Scanners produce signals only; no order placement or auto-trading is performed.
- The control center uses public market data and does not use private exchange endpoints.
- No source scanner repository is modified by this control center.
