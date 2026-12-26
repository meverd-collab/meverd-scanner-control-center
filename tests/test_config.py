import unittest
from control_center.config import from_env


class ConfigTests(unittest.TestCase):
    def base(self):
        return {
            "RUN_ICHIMOKU": "true", "ICHI_EXCHANGES": "Wallex, Bitpin",
            "RUN_SUPERTREND": "true", "ST_EXCHANGES": "Binance,Wallex",
            "RUN_GOLD": "true", "GOLD_EXCHANGES": "Kifpool,Wallex",
            "CRYPTO_DIRECTION": "SELL", "GOLD_DIRECTION": "BOTH",
            "PREFLIGHT_ONLY": "true",
        }

    def test_reads_independent_repository_and_exchange_selections(self):
        c = from_env(self.base())
        self.assertTrue(c.ichimoku.enabled)
        self.assertEqual(c.ichimoku.exchanges, ("Bitpin", "Wallex"))
        self.assertTrue(c.supertrend.enabled)
        self.assertEqual(c.supertrend.exchanges, ("Binance", "Wallex"))
        self.assertTrue(c.gold.enabled)
        self.assertEqual(c.gold.exchanges, ("Kifpool", "Wallex"))
        self.assertEqual(c.ichimoku.direction, "SELL")
        self.assertEqual(c.supertrend.direction, "SELL")
        self.assertEqual(c.gold.direction, "BOTH")
        self.assertTrue(c.preflight_only)

    def test_unchecked_repository_is_not_selected(self):
        c = from_env({
            "RUN_ICHIMOKU": "false", "RUN_SUPERTREND": "true",
            "ST_EXCHANGES": "Tabdeal", "CRYPTO_DIRECTION": "BUY",
        })
        self.assertFalse(c.ichimoku.enabled)
        self.assertEqual(c.ichimoku.exchanges, ())
        self.assertTrue(c.supertrend.enabled)
        self.assertEqual(c.supertrend.exchanges, ("Tabdeal",))

    def test_requires_at_least_one_repository(self):
        with self.assertRaisesRegex(ValueError, "Select at least one source repository"):
            from_env({})

    def test_selected_repository_requires_exchange(self):
        with self.assertRaisesRegex(ValueError, "provide at least one exchange"):
            from_env({"RUN_GOLD": "true"})

    def test_rejects_exchange_for_unselected_repository(self):
        with self.assertRaisesRegex(ValueError, "repository is not selected"):
            from_env({"ICHI_EXCHANGES": "Wallex", "RUN_ICHIMOKU": "false"})

    def test_rejects_unsupported_exchange(self):
        with self.assertRaisesRegex(ValueError, "Unsupported gold exchange"):
            from_env({"RUN_GOLD": "true", "GOLD_EXCHANGES": "Binance"})

    def test_rejects_invalid_direction(self):
        with self.assertRaisesRegex(ValueError, "CRYPTO_DIRECTION"):
            from_env({**self.base(), "CRYPTO_DIRECTION": "LONG"})


if __name__ == "__main__":
    unittest.main()
