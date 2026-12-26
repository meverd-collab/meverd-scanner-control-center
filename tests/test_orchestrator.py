import unittest

from control_center.config import from_env
from control_center.orchestrator import make_tasks, _direction


class OrchestratorPlanTests(unittest.TestCase):
    def env(self):
        return {
            "ICHI_WALLEX": "true", "ICHI_BITPIN": "true",
            "ST_BINANCE": "true", "ST_WALLEX": "true",
            "GOLD_KIFPOOL": "true",
            "CRYPTO_DIRECTION": "SELL", "GOLD_DIRECTION": "BOTH",
            "PREFLIGHT_ONLY": "true",
        }

    def test_builds_independent_scanner_tasks_from_checkboxes(self):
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

    def test_direction_detection(self):
        self.assertEqual(_direction({"Direction": "buy"}), "BUY")
        self.assertEqual(_direction({"Category": "Ichimoku Sell"}), "SELL")
        self.assertEqual(_direction({"Category": "unknown"}), "")


if __name__ == "__main__":
    unittest.main()
