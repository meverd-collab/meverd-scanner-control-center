import unittest

from control_center.config import from_env
from control_center.orchestrator import make_tasks, _direction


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

    def test_direction_detection(self):
        self.assertEqual(_direction({"Direction": "buy"}), "BUY")
        self.assertEqual(_direction({"Category": "Ichimoku Sell"}), "SELL")
        self.assertEqual(_direction({"Category": "unknown"}), "")


if __name__ == "__main__":
    unittest.main()
