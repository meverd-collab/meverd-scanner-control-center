import unittest
from control_center.config import from_env


class ConfigTests(unittest.TestCase):
    def base(self):
        return {
            "ICHI_WALLEX": "true", "ICHI_BITPIN": "true",
            "ST_BINANCE": "true", "ST_WALLEX": "true",
            "GOLD_KIFPOOL": "true", "GOLD_WALLEX": "true",
            "CRYPTO_DIRECTION": "SELL", "GOLD_DIRECTION": "BOTH",
            "PREFLIGHT_ONLY": "true",
        }

    def test_reads_independent_exchange_checkboxes(self):
        c = from_env(self.base())
        self.assertEqual(c.ichimoku.exchanges, ("Bitpin", "Wallex"))
        self.assertEqual(c.supertrend.exchanges, ("Binance", "Wallex"))
        self.assertEqual(c.gold.exchanges, ("Kifpool", "Wallex"))
        self.assertEqual(c.ichimoku.direction, "SELL")
        self.assertEqual(c.supertrend.direction, "SELL")
        self.assertEqual(c.gold.direction, "BOTH")
        self.assertTrue(c.preflight_only)

    def test_requires_at_least_one_exchange(self):
        with self.assertRaisesRegex(ValueError, "Select at least one exchange"):
            from_env({"CRYPTO_DIRECTION": "BUY", "GOLD_DIRECTION": "BUY"})

    def test_rejects_invalid_direction(self):
        with self.assertRaisesRegex(ValueError, "CRYPTO_DIRECTION"):
            from_env({**self.base(), "CRYPTO_DIRECTION": "LONG"})


if __name__ == "__main__":
    unittest.main()
