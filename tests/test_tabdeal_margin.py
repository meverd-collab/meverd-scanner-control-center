import unittest
from unittest import mock

from control_center.tabdeal_margin import (
    classify_margin_symbol,
    fetch_margin_catalogue,
    normalize_symbol,
)


class TabdealMarginClassificationTests(unittest.TestCase):
    def test_normalizes_common_symbol_formats(self):
        self.assertEqual(normalize_symbol("BTC_USDT"), "BTCUSDT")
        self.assertEqual(normalize_symbol("btc/usdt"), "BTCUSDT")
        self.assertEqual(normalize_symbol("BTC-USDT"), "BTCUSDT")

    def test_marks_listed_pair_as_leveraged_and_other_as_non_leveraged(self):
        catalogue = {
            "available": True,
            "symbols": {"BTCUSDT": {"tabdealSymbol": "BTC_USDT"}},
        }
        self.assertEqual(classify_margin_symbol("BTC/USDT", catalogue), "اهرم‌دار")
        self.assertEqual(classify_margin_symbol("ETHUSDT", catalogue), "غیر‌اهرم‌دار")

    def test_api_failure_is_unknown_not_non_leveraged(self):
        catalogue = {"available": False, "symbols": {}, "error": "timeout"}
        self.assertEqual(classify_margin_symbol("BTCUSDT", catalogue), "نامشخص")

    def test_fetch_parses_api_records_without_credentials(self):
        payload = {
            "data": [
                {"symbol": "BTCUSDT", "tabdealSymbol": "BTC_USDT",
                 "assetName": "BTC", "isBorrowable": True, "maxLeverage": 10},
                {"symbol": "BTCUSDT", "tabdealSymbol": "BTC_USDT",
                 "assetName": "USDT", "isBorrowable": True, "maxLeverage": 10},
            ]
        }
        response = mock.MagicMock()
        response.status = 200
        response.read.return_value = __import__("json").dumps(payload).encode()
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        with mock.patch("control_center.tabdeal_margin.urllib.request.urlopen",
                        return_value=response) as urlopen:
            result = fetch_margin_catalogue()
        self.assertTrue(result["available"])
        self.assertEqual(result["unique_symbols"], 1)
        self.assertIn("BTCUSDT", result["symbols"])
        self.assertEqual(result["symbols"]["BTCUSDT"]["baseBorrowable"], True)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.get_header("Authorization"))

    def test_margin_status_column_is_adjacent_to_symbol(self):
        from openpyxl import Workbook
        from control_center.orchestrator import _write_sheet
        wb = Workbook()
        ws = wb.active
        _write_sheet(ws, [{"Scanner": "Ichimoku", "Exchange": "Tabdeal",
                           "Symbol": "BTCUSDT", "Direction": "BUY",
                           "Margin_Status": "اهرم‌دار"}])
        headers = [cell.value for cell in ws[1]]
        self.assertEqual(headers[headers.index("Symbol") + 1], "Margin_Status")
        wb.close()


if __name__ == "__main__":
    unittest.main()
