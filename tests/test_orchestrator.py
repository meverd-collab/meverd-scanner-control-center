import unittest

from control_center.config import from_env
from control_center.orchestrator import make_tasks, _direction


class OrchestratorPlanTests(unittest.TestCase):
    def env(self):
        return {
            "RUN_ICHIMOKU": "true", "ICHIMOKU_EXCHANGES": "Wallex,Bitpin",
            "ICHIMOKU_DIRECTION": "BUY", "RUN_SUPERTREND": "true",
            "SUPERTREND_EXCHANGES": "Binance,Wallex", "SUPERTREND_DIRECTION": "SELL",
            "RUN_GOLD": "true", "GOLD_EXCHANGES": "Kifpool",
            "GOLD_DIRECTION": "BOTH", "CONFIRM_LIVE_SCANS": "NO",
        }

    def test_builds_independent_scanner_tasks(self):
        config = from_env(self.env())
        tasks = make_tasks(config)
        self.assertEqual(len(tasks), 4)  # two Ichimoku workflows + one each for other scanners
        ichi = [x for x in tasks if x["scanner"] == "Ichimoku"]
        self.assertEqual([x["exchanges"][0] for x in ichi], ["Wallex", "Bitpin"])
        st = next(x for x in tasks if x["scanner"] == "SuperTrend")
        self.assertEqual(st["direction"], "SELL")
        self.assertEqual(st["inputs"]["scan_binance"], "true")
        self.assertEqual(st["inputs"]["scan_wallex"], "true")
        gold = next(x for x in tasks if x["scanner"] == "Gold High Quality")
        self.assertEqual(gold["inputs"]["direction"], "BOTH")

    def test_direction_detection(self):
        self.assertEqual(_direction({"Direction": "buy"}), "BUY")
        self.assertEqual(_direction({"Category": "Ichimoku Sell"}), "SELL")
        self.assertEqual(_direction({"Category": "unknown"}), "")


if __name__ == "__main__":
    unittest.main()
