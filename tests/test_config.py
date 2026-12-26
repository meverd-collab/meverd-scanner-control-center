import unittest
from control_center.config import from_env, parse_exchanges

class ConfigTests(unittest.TestCase):
    def base(self):
        return {
            "RUN_ICHIMOKU": "true", "ICHIMOKU_EXCHANGES": "wallex, Bitpin, WALLEX",
            "ICHIMOKU_DIRECTION": "BUY", "RUN_SUPERTREND": "false",
            "SUPERTREND_EXCHANGES": "", "SUPERTREND_DIRECTION": "SELL",
            "RUN_GOLD": "true", "GOLD_EXCHANGES": "Kifpool,Wallex",
            "GOLD_DIRECTION": "BOTH", "CONFIRM_LIVE_SCANS": "NO",
        }

    def test_normalizes_and_deduplicates_exchanges(self):
        c = from_env(self.base())
        self.assertEqual(c.ichimoku.exchanges, ("Wallex", "Bitpin"))
        self.assertEqual(c.gold.exchanges, ("Kifpool", "Wallex"))
        self.assertFalse(c.confirm_live_scans)

    def test_requires_exchange_for_enabled_scanner(self):
        e = self.base(); e["ICHIMOKU_EXCHANGES"] = ""
        with self.assertRaisesRegex(ValueError, "at least one ichimoku exchange"):
            from_env(e)

    def test_rejects_unknown_exchange(self):
        with self.assertRaisesRegex(ValueError, "Unsupported exchange"):
            parse_exchanges("Ramzinex", ("Wallex",))

    def test_requires_at_least_one_scanner(self):
        e = self.base()
        for k in ("RUN_ICHIMOKU", "RUN_SUPERTREND", "RUN_GOLD"):
            e[k] = "false"
        with self.assertRaisesRegex(ValueError, "at least one scanner"):
            from_env(e)

if __name__ == "__main__":
    unittest.main()
